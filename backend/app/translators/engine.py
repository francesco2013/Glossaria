"""Translation execution loop over structure-aware chunks."""

from __future__ import annotations

import asyncio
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
    ProviderConfigError,
    ProviderError,
    chat_completion,
)

Emit = Callable[[dict[str, Any]], Awaitable[None]]
Progress = Callable[[], Awaitable[None]]


class FatalTranslationError(Exception):
    """A configuration/auth failure that will affect every remaining chunk."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def _is_fatal(exc: Exception) -> bool:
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
                if block.status in ("done",):
                    continue
                block.status = "translating"
                block.error = None

            messages = build_messages(
                chunk,
                self.settings,
                detected_source=self.detected_language,
            )
            try:
                raw = await chat_completion(
                    self.effective,
                    messages,
                    timeout=240.0,
                    max_tokens=None,
                    attempts=3,
                )
                results = parse_translations(raw, chunk.units)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - converted into structured user-facing errors
                if isinstance(exc, (ProviderError,)):
                    message = exc.message
                elif isinstance(exc, TranslationFormatError):
                    message = str(exc)
                else:
                    message = f"Unexpected translation error: {type(exc).__name__}: {exc}"
                if _is_fatal(exc):
                    await self._fail_blocks(chunk, message)
                    await self.on_progress()
                    raise FatalTranslationError(message) from exc
                await self._fail_blocks(chunk, message)
                await self.emit(
                    {
                        "type": "chunk_error",
                        "chunk_index": chunk.index,
                        "block_indices": chunk.block_indices,
                        "error": message,
                    }
                )
                await self.on_progress()
                continue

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
                block.text = result.get("text", "")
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
