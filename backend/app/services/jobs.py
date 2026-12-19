"""In-memory translation job orchestration with SSE progress events."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from app.models import (
    Block,
    CreateJobRequest,
    OutputBlock,
    ParsedDocument,
    RetryRequest,
    TranslationSettings,
)
from app.services.history import HistoryStore, utc_now
from app.services.sources import SourceStore
from app.translators.chunker import build_chunks, build_retry_chunks, needs_translation
from app.translators.engine import FatalTranslationError, TranslationEngine
from app.translators.providers import (
    EffectiveProvider,
    ProviderConfigError,
    ProviderError,
    ProviderStore,
)

logger = logging.getLogger("glossaria.jobs")


class JobError(Exception):
    """Base class for user-facing job errors."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class JobNotFoundError(JobError):
    def __init__(self, message: str = "Translation job not found."):
        super().__init__(message, status_code=404)


class JobConflictError(JobError):
    def __init__(self, message: str):
        super().__init__(message, status_code=409)


class EventBus:
    """Replayable in-memory event stream for one translation run."""

    def __init__(self) -> None:
        self._events: list[dict[str, Any]] = []
        self._condition = asyncio.Condition()
        self._closed = False
        self._seq = 0

    async def publish(self, event: dict[str, Any]) -> None:
        async with self._condition:
            if self._closed:
                return
            self._seq += 1
            payload = dict(event)
            payload["seq"] = self._seq
            self._events.append(payload)
            self._condition.notify_all()

    async def close(self) -> None:
        async with self._condition:
            self._closed = True
            self._condition.notify_all()

    async def stream(self, after: int = 0) -> AsyncIterator[str]:
        index = max(0, after)
        while True:
            batch: list[dict[str, Any]] = []
            closed = False
            async with self._condition:
                if index < len(self._events):
                    batch = self._events[index:]
                    index = len(self._events)
                closed = self._closed
                if not batch and not closed:
                    try:
                        await asyncio.wait_for(self._condition.wait(), timeout=15.0)
                    except asyncio.TimeoutError:
                        pass
                    if index < len(self._events):
                        batch = self._events[index:]
                        index = len(self._events)
                    closed = self._closed
            if batch:
                for event in batch:
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                continue
            if closed:
                break
            yield ": keep-alive\n\n"


@dataclass
class Job:
    id: str
    title: str
    document: ParsedDocument
    settings: TranslationSettings
    output_blocks: list[OutputBlock]
    status: str = "running"
    error: str | None = None
    effective: EffectiveProvider | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    bus: EventBus | None = None
    task: asyncio.Task | None = None
    run_id: int = 0
    chunk_count: int = 0
    cancel_requested: bool = False

    @property
    def translatable_indices(self) -> list[int]:
        return [i for i, block in enumerate(self.document.blocks) if needs_translation(block)]

    def done_count(self) -> int:
        return sum(
            1
            for index in self.translatable_indices
            if self.output_blocks[index].status == "done"
        )

    def summary(self) -> dict[str, Any]:
        total = len(self.translatable_indices)
        return {
            "job_id": self.id,
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "error": self.error,
            "run_id": self.run_id,
            "translated_blocks": self.done_count(),
            "total_translatable_blocks": total,
            "total_blocks": len(self.document.blocks),
            "chunk_count": self.chunk_count,
            "provider": self.settings.provider,
            "model": self.settings.model,
            "target_language": self.settings.target_language,
        }


def initial_output_blocks(blocks: list[Block]) -> list[OutputBlock]:
    output: list[OutputBlock] = []
    for block in blocks:
        data = block.model_dump(mode="json")
        if needs_translation(block):
            if block.type == "table":
                data["rows"] = [["" for _ in row] for row in (block.rows or [])]
                data["text"] = ""
            else:
                data["text"] = ""
            data["status"] = "pending"
            data["error"] = None
            output.append(OutputBlock(**data))
        else:
            data["status"] = "kept"
            data["error"] = None
            output.append(OutputBlock(**data))
    return output


class JobManager:
    def __init__(
        self,
        history: HistoryStore,
        providers: ProviderStore,
        sources: SourceStore | None = None,
    ):
        self.history = history
        self.providers = providers
        self.sources = sources
        self.jobs: dict[str, Job] = {}

    # -- helpers --------------------------------------------------------
    @staticmethod
    def _job_from_record(record: dict[str, Any]) -> Job:
        document = ParsedDocument.model_validate(record["document"])
        settings = TranslationSettings.model_validate(record["settings"])
        output = [OutputBlock.model_validate(item) for item in record["output_blocks"]]
        return Job(
            id=record["id"],
            title=record["title"],
            document=document,
            settings=settings,
            output_blocks=output,
            status=record["status"],
            error=record.get("error"),
            effective=None,
            created_at=record["created_at"],
            updated_at=record["updated_at"],
        )

    def get(self, job_id: str) -> Job | None:
        job = self.jobs.get(job_id)
        if job is not None:
            return job
        record = self.history.get(job_id)
        if record is None:
            return None
        job = self._job_from_record(record)
        self.jobs[job_id] = job
        return job

    def is_running(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        return bool(job and job.task is not None and not job.task.done())

    def forget(self, job_id: str) -> None:
        job = self.jobs.pop(job_id, None)
        if job is not None and job.task is not None and not job.task.done():
            job.cancel_requested = True
            job.task.cancel()

    def _resolve_effective(self, settings: TranslationSettings) -> EffectiveProvider:
        if not settings.target_language or settings.target_language not in _language_codes():
            raise JobError(f"Unsupported target language '{settings.target_language}'.")
        if settings.source_language != "auto" and settings.source_language not in _language_codes():
            raise JobError(f"Unsupported source language '{settings.source_language}'.")
        try:
            return self.providers.active_for_request(settings.provider, settings.model)
        except ProviderConfigError as exc:
            raise JobError(exc.message) from exc

    async def _persist(self, job: Job) -> None:
        try:
            await asyncio.to_thread(
                self.history.update,
                job.id,
                output_blocks=job.output_blocks,
                status="running",
                error=None,
            )
        except Exception:
            logger.exception("Could not persist translation progress for job %s", job.id)

    async def _finalize(
        self,
        job: Job,
        *,
        status: str,
        error: str | None,
        block_updates: list[dict[str, Any]] | None = None,
    ) -> None:
        job.status = status
        job.error = error
        job.updated_at = utc_now()
        try:
            await asyncio.to_thread(
                self.history.update,
                job.id,
                output_blocks=job.output_blocks,
                status=status,
                error=error,
            )
        except Exception:
            logger.exception("Could not save final state for job %s", job.id)
        bus = job.bus
        if bus is not None:
            await bus.publish(
                {
                    "type": "done",
                    "job_id": job.id,
                    "run_id": job.run_id,
                    "status": status,
                    "error": error,
                    "translated_blocks": job.done_count(),
                    "total_translatable_blocks": len(job.translatable_indices),
                    "chunk_count": job.chunk_count,
                    "block_updates": block_updates or [],
                }
            )
            await bus.close()

    def _unfinished_updates(self, job: Job, status: str, error: str | None) -> list[dict[str, Any]]:
        updates: list[dict[str, Any]] = []
        for index, block in enumerate(job.output_blocks):
            if block.status in ("pending", "translating"):
                block.status = status  # type: ignore[assignment]
                block.error = error
                updates.append({"block_index": index, "block": block.model_dump(mode="json")})
        return updates

    async def _run_job(self, job: Job, chunks: list[Any]) -> None:
        bus = job.bus
        assert bus is not None and job.effective is not None
        try:
            await bus.publish(
                {
                    "type": "job",
                    "job_id": job.id,
                    "run_id": job.run_id,
                    "title": job.title,
                    "total_blocks": len(job.document.blocks),
                    "total_translatable_blocks": len(job.translatable_indices),
                    "total_chunks": len(chunks),
                }
            )
            engine = TranslationEngine(
                blocks=job.document.blocks,
                output_blocks=job.output_blocks,
                settings=job.settings,
                effective=job.effective,
                detected_language=job.document.detected_language,
                emit=bus.publish,
                on_progress=lambda: self._persist(job),
            )
            await engine.run(chunks)
            failed = [
                index
                for index in job.translatable_indices
                if job.output_blocks[index].status != "done"
            ]
            if failed:
                status = "partial"
                error = (
                    f"{len(failed)} block(s) could not be translated. "
                    "Use Retry on the failed blocks to try again."
                )
            else:
                status = "completed"
                error = None
            await self._finalize(job, status=status, error=error)
        except asyncio.CancelledError:
            job.cancel_requested = True
            updates = self._unfinished_updates(job, "cancelled", None)
            await self._finalize(job, status="cancelled", error=None, block_updates=updates)
        except FatalTranslationError as exc:
            updates = self._unfinished_updates(job, "error", exc.message)
            await self._finalize(job, status="error", error=exc.message, block_updates=updates)
        except Exception as exc:  # noqa: BLE001 - user-facing fallback, never includes secrets
            logger.exception("Unexpected failure in translation job %s", job.id)
            message = (
                exc.message
                if isinstance(exc, (ProviderError, JobError))
                else "The translation stopped unexpectedly. Retry the unfinished blocks to continue."
            )
            updates = self._unfinished_updates(job, "error", message)
            await self._finalize(job, status="error", error=message, block_updates=updates)
        finally:
            job.task = None

    def _begin_run(self, job: Job, chunks: list[Any]) -> None:
        job.run_id += 1
        job.chunk_count = len(chunks)
        job.status = "running"
        job.error = None
        job.cancel_requested = False
        job.bus = EventBus()
        try:
            task = asyncio.get_running_loop().create_task(self._run_job(job, chunks))
        except RuntimeError:
            task = asyncio.ensure_future(self._run_job(job, chunks))
        job.task = task
        # Retrieve task exceptions so they are not logged as "never retrieved".
        task.add_done_callback(lambda finished: finished.exception() if not finished.cancelled() else None)

    def create_job(self, request: CreateJobRequest) -> Job:
        document = request.document
        settings = request.settings.model_copy()
        effective = self._resolve_effective(settings)
        settings.model = effective.model
        if not any(needs_translation(block) for block in document.blocks):
            raise JobError(
                "This document has no translatable content. Add some text or choose another file."
            )
        translatable = [block for block in document.blocks if needs_translation(block)]
        if not translatable:
            raise JobError("This document has no translatable content.")
        job_id = uuid.uuid4().hex
        source_claimed = False
        original_source_id = document.source_id
        if self.sources is not None and original_source_id:
            if not self.sources.claim(original_source_id, job_id):
                raise JobError(
                    "The original file is no longer available. Upload the document again before translating it."
                )
            source_claimed = True
            document = document.model_copy(update={"source_id": job_id})
        output = initial_output_blocks(document.blocks)
        title = (request.title or document.title or "Untitled translation").strip()[:250]
        try:
            self.history.create(
                record_id=job_id,
                document=document,
                settings=settings,
                output_blocks=output,
                title=title,
                provider_model=effective.model,
                status="running",
            )
        except Exception:
            if source_claimed and self.sources is not None:
                self.sources.delete(job_id)
            raise
        job = Job(
            id=job_id,
            title=title,
            document=document,
            settings=settings,
            output_blocks=output,
            status="running",
            effective=effective,
            created_at=utc_now(),
            updated_at=utc_now(),
            chunk_count=0,
        )
        chunks = build_chunks(document.blocks, settings)
        if not chunks:
            self.history.delete(job_id)
            if source_claimed and self.sources is not None:
                self.sources.delete(job_id)
            raise JobError("This document has no translatable content.")
        self.jobs[job_id] = job
        self._begin_run(job, chunks)
        return job

    def retry(self, job_id: str, request: RetryRequest) -> Job:
        job = self.get(job_id)
        if job is None:
            raise JobNotFoundError()
        if job.task is not None and not job.task.done():
            raise JobConflictError(
                "A translation is already running for this job. Wait for it to finish or cancel it first."
            )
        indices: list[int]
        if request.block_indices is not None:
            requested = request.block_indices
            invalid = [i for i in requested if not (0 <= i < len(job.document.blocks))]
            if invalid:
                raise JobError(f"Invalid block index: {invalid[0]}.")
            indices = [
                i
                for i in dict.fromkeys(requested)
                if needs_translation(job.document.blocks[i])
            ]
            if not indices:
                raise JobError("The selected block cannot be retried because it is not translatable.")
        else:
            indices = [
                i
                for i in job.translatable_indices
                if job.output_blocks[i].status != "done"
            ]
            if not indices:
                raise JobError("Every block is already translated; there is nothing to retry.")
        try:
            effective = self.providers.active_for_request(job.settings.provider, job.settings.model)
        except ProviderConfigError as exc:
            raise JobError(exc.message) from exc
        job.effective = effective
        # Reset only the selected blocks, preserving completed translations elsewhere.
        for index in indices:
            block = job.output_blocks[index]
            source = job.document.blocks[index]
            block.status = "pending"
            block.error = None
            if source.type == "table":
                block.rows = [["" for _ in row] for row in (source.rows or [])]
                block.text = ""
            else:
                block.text = ""
                block.rows = None if source.type != "table" else block.rows
        job.status = "running"
        job.error = None
        job.updated_at = utc_now()
        chunks = build_retry_chunks(job.document.blocks, indices, job.settings)
        if not chunks:
            raise JobError("The selected blocks have no translatable content.")
        self.history.update(
            job_id,
            output_blocks=job.output_blocks,
            status="running",
            error=None,
        )
        self._begin_run(job, chunks)
        return job

    async def cancel(self, job_id: str) -> Job:
        job = self.get(job_id)
        if job is None:
            raise JobNotFoundError()
        if job.task is not None and not job.task.done():
            job.cancel_requested = True
            job.task.cancel()
        return job

    async def wait(self, job_id: str, timeout: float = 5.0) -> Job | None:
        job = self.get(job_id)
        if job is not None and job.task is not None:
            try:
                await asyncio.wait_for(asyncio.shield(job.task), timeout=timeout)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                pass
            except Exception:
                pass
        return job

    def apply_client_edit(
        self, job_id: str, output_blocks: list[OutputBlock] | None, title: str | None
    ) -> None:
        job = self.get(job_id)
        if job is not None and output_blocks is not None:
            if len(output_blocks) != len(job.output_blocks):
                raise JobError("The edited block list does not match the saved document.")
            # Only editable (completed) text/table content is accepted from the client.
            for index, incoming in enumerate(output_blocks):
                current = job.output_blocks[index]
                if current.status in ("done", "kept"):
                    current.text = incoming.text
                    if current.type == "table":
                        current.rows = incoming.rows
            job.updated_at = utc_now()
        if title is not None and job is not None:
            job.title = title.strip()[:250]


def _language_codes() -> set[str]:
    from app.languages import LANGUAGE_MAP

    return set(LANGUAGE_MAP.keys())
