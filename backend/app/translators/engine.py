"""Translation execution loop over structure-aware chunks."""

from __future__ import annotations

import asyncio

import httpx
from typing import Any, Awaitable, Callable

from app.models import Block, OutputBlock, TranslationSettings
from app.translators.chunker import Chunk, Unit, needs_translation
from app.translators.prompts import (
    TranslationFormatError,
    build_messages,
    parse_translations,
)
from app.translators.providers import (
    EffectiveProvider,
    ProviderAuthError,
    ProviderCapacityError,
    ProviderConfigError,
    ProviderError,
    chat_completion,
    _make_client,
)

Emit = Callable[[dict[str, Any]], Awaitable[None]]
Progress = Callable[[], Awaitable[None]]


class FatalTranslationError(Exception):
    """A configuration/auth failure that will affect every remaining chunk."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _is_fatal(exc: Exception) -> bool:
    if isinstance(exc, ProviderCapacityError):
        return False
    if isinstance(exc, (ProviderAuthError, ProviderConfigError)):
        return True
    if isinstance(exc, ProviderError) and exc.status in (400, 402, 404, 405):
        return True
    return False


class TranslationEngine:
    def __init__(
        self,
        *,
        blocks: list[Block],
        output_blocks: list[OutputBlock],
        settings: TranslationSettings,
        effective: EffectiveProvider,
        detected_language: str | None,
        emit: Emit,
        on_progress: Progress,
    ) -> None:
        self.blocks = blocks
        self.output = output_blocks
        self.settings = settings
        self.effective = effective
        self.detected_language = detected_language
        self.emit = emit
        self.on_progress = on_progress
        self._table_parts: dict[int, dict[int, list[list[str]]]] = {}
        self._text_parts: dict[int, dict[int, str]] = {}
        self._chunk_count = 0

    def _mark_blocks(self, block_indices: list[int], status: str, error: str | None = None) -> None:
        for index in block_indices:
            if not (0 <= index < len(self.output)):
                continue
            block = self.output[index]
            if not needs_translation(self.blocks[index]):
                continue
            block.status = status  # type: ignore[assignment]
            block.error = error
            if status in ("pending", "cancelled"):
                if block.type == "table":
                    block.rows = None
                else:
                    block.text = ""

    async def _fail_blocks(self, chunk: Chunk, message: str) -> None:
        indices = [i for i in chunk.block_indices if needs_translation(self.blocks[i])]
        self._mark_blocks(indices, "error", message)
        await self.emit(
            {
                "type": "block_error",
                "block_indices": indices,
                "error": message,
                "chunk_index": chunk.index,
            }
        )

    def _all_table_parts_done(self, block_index: int, total: int) -> bool:
        return len(self._table_parts.get(block_index, {})) >= total

    async def run(self, chunks: list[Chunk]) -> None:
        """Translate all chunks. Per-chunk failures are recorded and skipped; fatal ones raise."""
        self._chunk_count = len(chunks)
        async with _make_client(240.0, provider=self.effective.preset, env=self.effective.env) as client:
            await self._run_chunks(chunks, client)

    async def _run_chunks(self, chunks: list[Chunk], client: httpx.AsyncClient) -> None:
        for chunk in chunks:
            await self.emit(
                {
                    "type": "chunk_start",
                    "chunk_index": chunk.index,
                    "chunk_count": self._chunk_count,
                    "block_indices": chunk.block_indices,
                    "unit_count": len(chunk.units),
                }
            )
            # Mark the blocks in this chunk as actively translating.
            for index in chunk.block_indices:
                if not (0 <= index < len(self.blocks)):
                    continue
                if not needs_translation(self.blocks[index]):
                    continue
                block = self.output[index]
                if block.status in ("done", "error"):
                    continue
                block.status = "translating"
                block.error = None

            results, failures = await self._translate_units(chunk, client)
            failed_indices: set[int] = set()
            for unit, message in failures:
                if unit.block_index not in failed_indices:
                    failed_indices.add(unit.block_index)
                    await self._fail_blocks(Chunk(chunk.index, [unit]), message)

            table_blocks_in_chunk: dict[int, int] = {}
            for unit in chunk.units:
                result = results.get(unit.unit_id)
                if result is None:
                    continue
                if unit.kind == "table":
                    parts = self._table_parts.setdefault(unit.block_index, {})
                    parts[unit.part_index] = result.get("rows") or []
                    table_blocks_in_chunk[unit.block_index] = unit.part_count
                    continue
                block = self.output[unit.block_index]
                translated = result.get("text", "")
                if unit.part_count > 1:
                    parts = self._text_parts.setdefault(unit.block_index, {})
                    parts[unit.part_index] = translated + unit.separator
                    if len(parts) != unit.part_count:
                        continue
                    translated = "".join(parts[index] for index in range(unit.part_count))
                    del self._text_parts[unit.block_index]
                block.text = translated
                block.status = "done"
                block.error = None
                await self.emit(
                    {
                        "type": "block",
                        "block_index": unit.block_index,
                        "block": block.model_dump(mode="json"),
                    }
                )
            for block_index, part_count in table_blocks_in_chunk.items():
                if not self._all_table_parts_done(block_index, part_count):
                    continue
                parts = self._table_parts.get(block_index, {})
                merged: list[list[str]] = []
                for part_index in range(part_count):
                    merged.extend(parts.get(part_index, []))
                block = self.output[block_index]
                block.rows = merged
                del self._table_parts[block_index]
                block.status = "done"
                block.error = None
                await self.emit(
                    {
                        "type": "block",
                        "block_index": block_index,
                        "block": block.model_dump(mode="json"),
                    }
                )
            await self.on_progress()
            await self.emit(
                {
                    "type": "chunk_done",
                    "chunk_index": chunk.index,
                    "chunk_count": self._chunk_count,
                    "block_indices": chunk.block_indices,
                }
            )

    async def _translate_units(
        self, chunk: Chunk, client: httpx.AsyncClient, *, recovery: bool = False
    ) -> tuple[dict[str, dict[str, Any]], list[tuple[Unit, str]]]:
        """Keep valid replies and isolate omitted/malformed units with bounded retries."""
        try:
            raw = await chat_completion(
                self.effective,
                build_messages(chunk, self.settings, detected_source=self.detected_language),
                timeout=240.0,
                max_tokens=None,
                attempts=3,
                client=client,
                allow_incomplete=True,
            )
            results = parse_translations(raw, chunk.units, allow_partial=True)
            missing = [unit for unit in chunk.units if unit.unit_id not in results]
            message = "The model omitted or returned invalid translations for these units."
        except asyncio.CancelledError:
            raise
        except (ProviderError, TranslationFormatError) as exc:
            message = exc.message if isinstance(exc, ProviderError) else str(exc)
            if _is_fatal(exc):
                raise FatalTranslationError(message) from exc
            results = {}
            missing = chunk.units
            # A transport/rate-limit failure has already been retried by the provider.
            if isinstance(exc, ProviderError) and not isinstance(exc, ProviderCapacityError):
                return results, [(unit, message) for unit in missing]
        if not missing:
            return results, []
        if recovery and len(missing) == 1:
            return results, [(missing[0], message)]
        failures = []
        # Halve malformed batches so one difficult unit cannot discard its neighbours.
        size = max(1, (len(missing) + 1) // 2)
        for start in range(0, len(missing), size):
            subset = missing[start:start + size]
            recovered, errors = await self._translate_units(
                Chunk(chunk.index, subset, chunk.context_before, chunk.context_after), client, recovery=True
            )
            results.update(recovered)
            failures.extend(errors)
        return results, failures
