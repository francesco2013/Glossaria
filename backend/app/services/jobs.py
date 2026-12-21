"""In-memory translation job orchestration with SSE progress events."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from pathlib import PurePath
from functools import cached_property
from typing import Any, AsyncIterator

from app.formats import EXTENSION_TO_PARSER
from app.models import (
    Block,
    CreateJobRequest,
    DocumentMetadata,
    OutputBlock,
    ParsedDocument,
    RetryRequest,
    TranslationSettings,
)
from app.services.history import HistoryStore, utc_now
from app.services.sources import SourceStore
from app.translators.chunker import build_chunks, build_retry_chunks, needs_translation
from app.translators.engine import FatalTranslationError, TranslationEngine
from app.translators.progress import block_word_count, compute_progress_percent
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


class BatchNotFoundError(JobError):
    def __init__(self, message: str = "Document queue not found."):
        super().__init__(message, status_code=404)


class BatchConflictError(JobError):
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
    run_started: bool = False
    batch_id: str | None = None
    batch_index: int | None = None
    live_translated_words: int = 0

    @cached_property
    def translatable_indices(self) -> list[int]:
        return [i for i, block in enumerate(self.document.blocks) if needs_translation(block)]

    @cached_property
    def total_translatable_words(self) -> int:
        return sum(block_word_count(self.document.blocks[i]) for i in self.translatable_indices)

    def done_count(self) -> int:
        return sum(
            1
            for index in self.translatable_indices
            if self.output_blocks[index].status == "done"
        )

    def completed_words(self) -> int:
        return sum(
            block_word_count(self.document.blocks[index])
            for index in self.translatable_indices
            if self.output_blocks[index].status == "done"
        )

    def translated_words(self) -> int:
        committed = self.completed_words()
        if self.status == "running":
            return min(self.total_translatable_words, max(committed, self.live_translated_words))
        return committed

    def progress_percent(self) -> int:
        return compute_progress_percent(
            translated_words=self.translated_words(),
            total_words=self.total_translatable_words,
            done_blocks=self.done_count(),
            total_blocks=len(self.translatable_indices),
            status=self.status,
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
            "translated_words": self.translated_words(),
            "total_translatable_words": self.total_translatable_words,
            "progress_percent": self.progress_percent(),
            "total_blocks": len(self.document.blocks),
            "chunk_count": self.chunk_count,
            "provider": self.settings.provider,
            "model": self.settings.model,
            "target_language": self.settings.target_language,
            "batch_id": self.batch_id,
            "batch_index": self.batch_index,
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
        # A local inference server usually has a single model/GPU queue.
        self._local_translation_lock = asyncio.Lock()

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
            batch_id=record.get("batch_id"),
            batch_index=record.get("batch_index"),
        )

    def _trim_cache(self, *, keep: str | None = None) -> None:
        # Keep recent finished jobs for SSE reconnects, and every live job.
        completed = [identifier for identifier, job in self.jobs.items()
                     if job.task is None or job.task.done()]
        excess = len(completed) - 32
        for identifier in completed:
            if excess <= 0:
                break
            if identifier != keep:
                self.jobs.pop(identifier, None)
                excess -= 1

    def get(self, job_id: str) -> Job | None:
        job = self.jobs.get(job_id)
        if job is not None:
            # Touch the insertion order so recently accessed jobs stay cached.
            self.jobs.pop(job_id)
            self.jobs[job_id] = job
            return job
        record = self.history.get(job_id)
        if record is None:
            return None
        job = self._job_from_record(record)
        self.jobs[job_id] = job
        self._trim_cache(keep=job_id)
        return job

    def is_running(self, job_id: str) -> bool:
        job = self.jobs.get(job_id)
        return bool(job and job.task is not None and not job.task.done())

    def forget(self, job_id: str) -> None:
        job = self.jobs.pop(job_id, None)
        if job is not None and job.task is not None and not job.task.done():
            job.cancel_requested = True
            job.task.cancel()

    def resolve_effective(self, settings: TranslationSettings) -> EffectiveProvider:
        if not settings.target_language or settings.target_language not in _language_codes():
            raise JobError(f"Unsupported target language '{settings.target_language}'.")
        if settings.source_language != "auto" and settings.source_language not in _language_codes():
            raise JobError(f"Unsupported source language '{settings.source_language}'.")
        try:
            return self.providers.active_for_request(settings.provider, settings.model)
        except ProviderConfigError as exc:
            raise JobError(exc.message) from exc

    # Backwards-compatible private alias used internally.
    _resolve_effective = resolve_effective

    async def _persist(self, job: Job) -> None:
        try:
            # A cancelled await does not stop a worker thread. Let this write
            # complete before finalization can write the terminal snapshot.
            write = asyncio.create_task(asyncio.to_thread(
                self.history.update,
                job.id,
                output_blocks=job.output_blocks,
                status="running",
                error=None,
            ))
            try:
                await asyncio.shield(write)
            except asyncio.CancelledError:
                await write
                raise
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
        job.live_translated_words = job.completed_words()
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
                    "translated_words": job.translated_words(),
                    "total_translatable_words": job.total_translatable_words,
                    "progress_percent": job.progress_percent(),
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
        job.run_started = True
        job.live_translated_words = job.completed_words()
        try:
            if job.cancel_requested:
                raise asyncio.CancelledError
            await bus.publish(
                {
                    "type": "job",
                    "job_id": job.id,
                    "run_id": job.run_id,
                    "title": job.title,
                    "total_blocks": len(job.document.blocks),
                    "total_translatable_blocks": len(job.translatable_indices),
                    "translated_words": job.translated_words(),
                    "total_translatable_words": job.total_translatable_words,
                    "progress_percent": job.progress_percent(),
                    "total_chunks": len(chunks),
                }
            )

            def _record_word_progress(words: int) -> None:
                if words > job.live_translated_words:
                    job.live_translated_words = words

            engine = TranslationEngine(
                blocks=job.document.blocks,
                output_blocks=job.output_blocks,
                settings=job.settings,
                effective=job.effective,
                detected_language=job.document.detected_language,
                emit=bus.publish,
                on_progress=lambda: self._persist(job),
                on_word_progress=_record_word_progress,
            )
            if job.effective.preset.cold_start:
                async with self._local_translation_lock:
                    await engine.run(chunks)
            else:
                await engine.run(chunks)
            failed = [
                index
                for index in job.translatable_indices
                if job.output_blocks[index].status != "done"
            ]
            if failed:
                status = "partial"
                detail = next((job.output_blocks[index].error for index in failed
                               if job.output_blocks[index].error), None)
                error = f"{len(failed)} block(s) could not be translated."
                if detail:
                    error += f" {detail}"
                error += " Retry unfinished blocks to continue."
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
            self._trim_cache()

    def _begin_run(self, job: Job, chunks: list[Any]) -> None:
        job.run_id += 1
        job.chunk_count = len(chunks)
        job.status = "running"
        job.error = None
        job.cancel_requested = False
        job.run_started = False
        job.bus = EventBus()
        try:
            task = asyncio.get_running_loop().create_task(self._run_job(job, chunks))
        except RuntimeError:
            task = asyncio.ensure_future(self._run_job(job, chunks))
        job.task = task
        # Retrieve task exceptions so they are not logged as "never retrieved".
        task.add_done_callback(lambda finished: finished.exception() if not finished.cancelled() else None)

    def create_job(
        self,
        request: CreateJobRequest,
        *,
        batch_id: str | None = None,
        batch_index: int | None = None,
    ) -> Job:
        document = request.document
        settings = request.settings.model_copy()
        effective = self.resolve_effective(settings)
        settings.model = effective.model
        if not any(needs_translation(block) for block in document.blocks):
            raise JobError(
                "This document has no translatable content. Add some text or choose another file."
            )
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
                batch_id=batch_id,
                batch_index=batch_index,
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
            batch_id=batch_id,
            batch_index=batch_index,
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
        if job.status == "running" and job.task is not None and not job.task.done() and not job.cancel_requested:
            job.cancel_requested = True
            if job.run_started:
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


def _guess_format(filename: str | None) -> str | None:
    if not filename:
        return None
    return EXTENSION_TO_PARSER.get(PurePath(filename).suffix.lower())


def _title_from_filename(filename: str | None) -> str:
    if not filename:
        return "Untitled document"
    stem = PurePath(filename).stem.replace("_", " ").replace("-", " ").strip()
    return (stem or "Untitled document")[:250]


@dataclass(frozen=True)
class StagedUpload:
    source_id: str
    size: int


@dataclass
class BatchItem:
    """One document in a sequential translation queue."""

    id: str
    index: int
    filename: str | None
    size: int
    title: str
    format: str | None = None
    state: str = "queued"
    error: str | None = None
    job_id: str | None = None
    history_id: str | None = None
    source_id: str | None = None
    data: bytes | None = None
    translated_blocks: int = 0
    total_translatable_blocks: int = 0
    translated_words: int = 0
    total_translatable_words: int = 0
    total_blocks: int = 0
    chunk_count: int = 0
    cancel_requested: bool = False

    @property
    def progress(self) -> int:
        status = "error" if self.state == "failed" else self.state
        return compute_progress_percent(
            translated_words=self.translated_words,
            total_words=self.total_translatable_words,
            done_blocks=self.translated_blocks,
            total_blocks=self.total_translatable_blocks,
            status=status,
        )

    def summary(self) -> dict[str, Any]:
        return {
            "item_id": self.id,
            "index": self.index,
            "position": self.index + 1,
            "filename": self.filename,
            "title": self.title,
            "format": self.format,
            "size": self.size,
            "state": self.state,
            "error": self.error,
            "job_id": self.job_id,
            "history_id": self.history_id,
            "translated_blocks": self.translated_blocks,
            "total_translatable_blocks": self.total_translatable_blocks,
            "translated_words": self.translated_words,
            "total_translatable_words": self.total_translatable_words,
            "total_blocks": self.total_blocks,
            "chunk_count": self.chunk_count,
            "progress": self.progress,
        }

    @classmethod
    def from_record(cls, data: dict[str, Any], *, fallback_index: int = 0) -> "BatchItem":
        state = data.get("state")
        if state not in ("queued", "parsing", "translating", "completed", "failed", "cancelled"):
            state = "queued"
        try:
            index = int(data.get("index", fallback_index))
        except (TypeError, ValueError):
            index = fallback_index
        return cls(
            id=str(data.get("item_id") or data.get("id") or uuid.uuid4().hex),
            index=index,
            filename=data.get("filename"),
            size=int(data.get("size") or 0),
            title=str(data.get("title") or _title_from_filename(data.get("filename"))),
            format=data.get("format"),
            state=state,
            error=data.get("error"),
            job_id=data.get("job_id"),
            history_id=data.get("history_id"),
            source_id=data.get("source_id"),
            translated_blocks=int(data.get("translated_blocks") or 0),
            total_translatable_blocks=int(data.get("total_translatable_blocks") or 0),
            translated_words=int(data.get("translated_words") or 0),
            total_translatable_words=int(data.get("total_translatable_words") or 0),
            total_blocks=int(data.get("total_blocks") or 0),
            chunk_count=int(data.get("chunk_count") or 0),
        )


@dataclass
class Batch:
    id: str
    title: str
    items: list[BatchItem]
    settings: TranslationSettings
    status: str = "running"
    error: str | None = None
    created_at: str = field(default_factory=utc_now)
    updated_at: str = field(default_factory=utc_now)
    bus: EventBus | None = None
    task: asyncio.Task | None = None
    run_id: int = 0
    cancel_requested: bool = False
    current_index: int = 0
    current_item_id: str | None = None

    def summary(self) -> dict[str, Any]:
        documents = [item.summary() for item in self.items]
        completed = sum(1 for item in self.items if item.state == "completed")
        failed = sum(1 for item in self.items if item.state == "failed")
        cancelled = sum(1 for item in self.items if item.state == "cancelled")
        pending = sum(
            1 for item in self.items if item.state in ("queued", "parsing", "translating")
        )
        return {
            "batch_id": self.id,
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "error": self.error,
            "run_id": self.run_id,
            "documents": documents,
            "total_documents": len(self.items),
            "current_index": self.current_index,
            "current_item_id": self.current_item_id,
            "completed_documents": completed,
            "failed_documents": failed,
            "cancelled_documents": cancelled,
            "pending_documents": pending,
            "translated_blocks": sum(item.translated_blocks for item in self.items),
            "total_translatable_blocks": sum(
                item.total_translatable_blocks for item in self.items
            ),
            "translated_words": sum(item.translated_words for item in self.items),
            "total_translatable_words": sum(
                item.total_translatable_words for item in self.items
            ),
            "provider": self.settings.provider,
            "model": self.settings.model,
            "target_language": self.settings.target_language,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class BatchManager:
    """Sequential multi-document queue built on top of :class:`JobManager`.

    Only one document is translated at a time so the active provider is never
    overwhelmed. Every document still gets its own history record and job.
    """

    def __init__(
        self,
        history: HistoryStore,
        providers: ProviderStore,
        sources: SourceStore | None = None,
        jobs: JobManager | None = None,
    ):
        self.history = history
        self.providers = providers
        self.sources = sources
        self.jobs = jobs or JobManager(history, providers, sources)
        self.batches: dict[str, Batch] = {}

    # -- helpers --------------------------------------------------------
    def _documents_payload(self, batch: Batch) -> list[dict[str, Any]]:
        payload: list[dict[str, Any]] = []
        for item in batch.items:
            record = item.summary()
            record["source_id"] = item.source_id
            payload.append(record)
        return payload

    def _batch_from_record(self, record: dict[str, Any]) -> Batch:
        settings = TranslationSettings.model_validate(record.get("settings") or {})
        items = [
            BatchItem.from_record(item, fallback_index=index)
            for index, item in enumerate(record.get("documents") or [])
            if isinstance(item, dict)
        ]
        return Batch(
            id=record["id"],
            title=record.get("title") or "Document queue",
            items=items,
            settings=settings,
            status=record.get("status") or "completed",
            error=record.get("error"),
            created_at=record.get("created_at") or utc_now(),
            updated_at=record.get("updated_at") or utc_now(),
        )

    def _trim_finished_batches(self, keep: str | None = None) -> None:
        if self.sources is None:
            return  # In-memory batches may still own failed upload bytes.
        finished = [identifier for identifier, batch in self.batches.items()
                    if batch.task is None or batch.task.done()]
        excess = len(finished) - 16
        for identifier in finished:
            if excess <= 0:
                break
            if identifier != keep:
                self.batches.pop(identifier, None)
                excess -= 1

    def get_batch(self, batch_id: str) -> Batch | None:
        batch = self.batches.get(batch_id)
        if batch is not None:
            self.batches.pop(batch_id)
            self.batches[batch_id] = batch
            return batch
        record = self.history.get_batch(batch_id)
        if record is None:
            return None
        batch = self._batch_from_record(record)
        self.batches[batch_id] = batch
        self._trim_finished_batches(keep=batch_id)
        return batch

    def is_running(self, batch_id: str) -> bool:
        batch = self.batches.get(batch_id)
        return bool(batch and batch.task is not None and not batch.task.done())

    def forget_batch(self, batch_id: str) -> None:
        batch = self.batches.pop(batch_id, None)
        if batch is not None and batch.task is not None and not batch.task.done():
            batch.cancel_requested = True
            batch.task.cancel()

    @staticmethod
    def _find_item(batch: Batch, item_id: str) -> BatchItem | None:
        for item in batch.items:
            if item.id == item_id:
                return item
        return None

    def _item_bytes(self, item: BatchItem) -> bytes | None:
        if self.sources is not None and item.source_id:
            data = self.sources.read_staged(item.source_id)
            if data is not None:
                return data
        return item.data

    async def _persist_batch_state(self, batch: Batch) -> None:
        try:
            await asyncio.to_thread(
                self.history.update_batch,
                batch.id,
                status=batch.status,
                error=batch.error,
                documents=self._documents_payload(batch),
            )
        except Exception:
            logger.exception("Could not persist document queue %s", batch.id)

    async def _publish(self, batch: Batch, event: dict[str, Any]) -> None:
        bus = batch.bus
        if bus is None:
            return
        payload = dict(event)
        payload.setdefault("batch_id", batch.id)
        payload["summary"] = batch.summary()
        await bus.publish(payload)

    async def _publish_batch(self, batch: Batch) -> None:
        await self._publish(batch, {"type": "batch"})

    async def _publish_item(self, batch: Batch, item: BatchItem) -> None:
        await self._publish(batch, {"type": "item", "item": item.summary()})

    async def _publish_done(self, batch: Batch) -> None:
        await self._publish(
            batch,
            {"type": "done", "status": batch.status, "error": batch.error},
        )

    # -- lifecycle ------------------------------------------------------
    def create_batch(
        self,
        files: list[tuple[str, bytes | StagedUpload]],
        settings: TranslationSettings,
        title: str | None = None,
    ) -> Batch:
        if not files:
            raise JobError("Select at least one document to translate.")
        if len(files) > 50:
            raise JobError("A queue can contain at most 50 documents.")
        resolved = settings.model_copy()
        effective = self.jobs.resolve_effective(resolved)
        resolved.model = effective.model
        items: list[BatchItem] = []
        staged: list[str] = []
        try:
            for index, (filename, data) in enumerate(files):
                if not data:
                    raise JobError(f"'{filename}' is empty. Remove it and try again.")
                source_id: str | None = None
                if isinstance(data, StagedUpload):
                    if self.sources is None:
                        raise JobError("Local source storage is unavailable.")
                    source_id, size = data.source_id, data.size
                    staged.append(source_id)
                else:
                    size = len(data)
                    if self.sources is not None:
                        try:
                            source_id = self.sources.stage(data)
                        except Exception as exc:
                            raise JobError("Could not store the uploaded documents locally.") from exc
                        staged.append(source_id)
                items.append(
                    BatchItem(
                        id=uuid.uuid4().hex,
                        index=index,
                        filename=filename or "upload",
                        size=size,
                        title=_title_from_filename(filename),
                        format=_guess_format(filename),
                        source_id=source_id,
                        data=data if isinstance(data, bytes) and self.sources is None else None,
                    )
                )
        except Exception:
            for source_id in staged:
                if self.sources is not None:
                    self.sources.discard_staged(source_id)
            raise
        batch_id = uuid.uuid4().hex
        cleaned_title = (title or "").strip()[:250]
        if not cleaned_title:
            cleaned_title = (
                items[0].title if len(items) == 1 else f"{len(items)} documents"
            )
        batch = Batch(
            id=batch_id,
            title=cleaned_title or "Document queue",
            items=items,
            settings=resolved,
            status="running",
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        try:
            self.history.create_batch(
                batch_id=batch_id,
                title=batch.title,
                settings=resolved,
                documents=self._documents_payload(batch),
                status="running",
            )
        except Exception:
            for source_id in staged:
                if self.sources is not None:
                    self.sources.discard_staged(source_id)
            raise
        self.batches[batch_id] = batch
        self._begin_run(batch, [item.id for item in items])
        return batch

    def _begin_run(self, batch: Batch, item_ids: list[str]) -> None:
        batch.run_id += 1
        batch.status = "running"
        batch.error = None
        batch.cancel_requested = False
        first = self._find_item(batch, item_ids[0]) if item_ids else None
        batch.current_index = first.index + 1 if first else 0
        batch.current_item_id = first.id if first else None
        batch.bus = EventBus()
        try:
            task = asyncio.get_running_loop().create_task(self._run_batch(batch, item_ids))
        except RuntimeError:
            task = asyncio.ensure_future(self._run_batch(batch, item_ids))
        batch.task = task
        task.add_done_callback(
            lambda finished: finished.exception() if not finished.cancelled() else None
        )

    async def _run_batch(self, batch: Batch, item_ids: list[str]) -> None:
        try:
            await self._publish_batch(batch)
            for item_id in item_ids:
                if batch.cancel_requested:
                    break
                item = self._find_item(batch, item_id)
                if item is None or item.state != "queued":
                    continue
                await self._process_item(batch, item)
            for item in batch.items:
                if item.state == "queued":
                    item.state = "cancelled"
                    item.cancel_requested = True
            await self._finalize_batch(batch)
        except asyncio.CancelledError:
            for item in batch.items:
                if item.state in ("queued", "parsing", "translating"):
                    item.state = "cancelled"
                    item.error = None
            await self._finalize_batch(batch)
        except Exception:  # noqa: BLE001 - keep the queue record consistent
            logger.exception("Unexpected failure in document queue %s", batch.id)
            for item in batch.items:
                if item.state in ("queued", "parsing", "translating"):
                    item.state = "failed"
                    item.error = "The queue stopped unexpectedly."
            batch.status = "error"
            batch.error = "The queue stopped unexpectedly."
            await self._finalize_batch(batch)
        finally:
            batch.task = None
            self._trim_finished_batches(keep=batch.id)

    async def _process_item(self, batch: Batch, item: BatchItem) -> None:
        try:
            batch.current_item_id = item.id
            batch.current_index = item.index + 1
            job: Job | None = None
            if item.job_id:
                existing = self.jobs.get(item.job_id)
                if existing is not None:
                    job = existing
                    if job.status == "completed":
                        item.state = "completed"
                        item.error = None
                        item.translated_blocks = job.done_count()
                        item.total_translatable_blocks = len(job.translatable_indices)
                        item.translated_words = job.translated_words()
                        item.total_translatable_words = job.total_translatable_words
                        item.total_blocks = len(job.document.blocks)
                        await self._publish_item(batch, item)
                        await self._persist_batch_state(batch)
                        return
                    item.state = "translating"
                    item.error = None
                    item.translated_blocks = job.done_count()
                    item.total_translatable_blocks = len(job.translatable_indices)
                    item.translated_words = job.translated_words()
                    item.total_translatable_words = job.total_translatable_words
                    item.total_blocks = len(job.document.blocks)
                    await self._publish_item(batch, item)
                    await self._persist_batch_state(batch)
                    if item.cancel_requested or batch.cancel_requested:
                        item.state = "cancelled"
                        await self._publish_item(batch, item)
                        await self._persist_batch_state(batch)
                        return
                    try:
                        job = self.jobs.retry(item.job_id, RetryRequest())
                    except (JobError, ProviderError) as exc:
                        message = getattr(exc, "message", str(exc))
                        item.state = "failed"
                        item.error = message
                        await self._publish_item(batch, item)
                        await self._persist_batch_state(batch)
                        return
                    except Exception:  # noqa: BLE001
                        logger.exception("Could not retry queue item %s", item.id)
                        item.state = "failed"
                        item.error = "This document could not be retried."
                        await self._publish_item(batch, item)
                        await self._persist_batch_state(batch)
                        return
                else:
                    # The saved job disappeared; parse the original again if possible.
                    item.job_id = None
                    item.history_id = None

            if job is None:
                item.state = "parsing"
                item.error = None
                item.translated_blocks = 0
                item.total_translatable_blocks = 0
                item.translated_words = 0
                item.total_translatable_words = 0
                item.total_blocks = 0
                item.chunk_count = 0
                await self._publish_item(batch, item)
                await self._persist_batch_state(batch)
                if item.cancel_requested or batch.cancel_requested:
                    item.state = "cancelled"
                    await self._publish_item(batch, item)
                    await self._persist_batch_state(batch)
                    return
                data = await asyncio.to_thread(self._item_bytes, item)
                if not data:
                    raise JobError(
                        "The original file is no longer available. Add the document again."
                    )
                # Keep the bytes in memory until a job owns the source so parse
                # failures can be retried even if staging was cleaned up.
                if self.sources is None:
                    item.data = data
                from app.parsers import ParserError, UnsupportedFormatError, parse_bytes

                try:
                    document = await asyncio.to_thread(
                        parse_bytes, data, item.filename or "upload"
                    )
                except UnsupportedFormatError as exc:
                    item.state = "failed"
                    item.error = str(exc)
                    await self._publish_item(batch, item)
                    await self._persist_batch_state(batch)
                    return
                except ParserError as exc:
                    item.state = "failed"
                    item.error = str(exc)
                    await self._publish_item(batch, item)
                    await self._persist_batch_state(batch)
                    return
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Could not parse queue item %s", item.id)
                    item.state = "failed"
                    item.error = (
                        "The document could not be parsed because of an unexpected error "
                        f"({type(exc).__name__})."
                    )
                    await self._publish_item(batch, item)
                    await self._persist_batch_state(batch)
                    return
                if item.cancel_requested or batch.cancel_requested:
                    item.state = "cancelled"
                    await self._publish_item(batch, item)
                    await self._persist_batch_state(batch)
                    return
                if item.source_id:
                    document = document.model_copy(update={"source_id": item.source_id})
                item.format = document.format
                item.title = (document.title or item.title or _title_from_filename(item.filename))[
                    :250
                ]
                item.total_blocks = len(document.blocks)
                item.total_translatable_blocks = sum(
                    1 for block in document.blocks if needs_translation(block)
                )
                item.total_translatable_words = sum(
                    block_word_count(block) for block in document.blocks if needs_translation(block)
                )
                try:
                    job = self.jobs.create_job(
                        CreateJobRequest(
                            document=document,
                            settings=batch.settings,
                            title=item.title,
                        ),
                        batch_id=batch.id,
                        batch_index=item.index,
                    )
                except (JobError, ProviderError) as exc:
                    message = getattr(exc, "message", str(exc))
                    item.state = "failed"
                    item.error = message
                    await self._publish_item(batch, item)
                    await self._persist_batch_state(batch)
                    return
                except Exception:  # noqa: BLE001
                    logger.exception("Could not start translation for queue item %s", item.id)
                    item.state = "failed"
                    item.error = "The translation could not be started for this document."
                    await self._publish_item(batch, item)
                    await self._persist_batch_state(batch)
                    return
                item.job_id = job.id
                item.history_id = job.id
                item.data = None
                item.state = "translating"
                item.chunk_count = job.chunk_count
                item.total_blocks = len(job.document.blocks)
                item.total_translatable_blocks = len(job.translatable_indices)
                item.translated_blocks = job.done_count()
                item.total_translatable_words = job.total_translatable_words
                item.translated_words = job.translated_words()
                await self._publish_item(batch, item)
                await self._persist_batch_state(batch)

            assert job is not None
            while job.task is not None and not job.task.done():
                await asyncio.sleep(0.1)
                done = job.done_count()
                total = len(job.translatable_indices)
                done_words = job.translated_words()
                total_words = job.total_translatable_words
                if (
                    done != item.translated_blocks
                    or total != item.total_translatable_blocks
                    or done_words != item.translated_words
                    or total_words != item.total_translatable_words
                ):
                    item.translated_blocks = done
                    item.total_translatable_blocks = total
                    item.translated_words = done_words
                    item.total_translatable_words = total_words
                    await self._publish_item(batch, item)
            job = self.jobs.get(item.job_id) or job
            item.chunk_count = job.chunk_count or item.chunk_count
            item.total_blocks = len(job.document.blocks)
            item.total_translatable_blocks = len(job.translatable_indices)
            item.translated_blocks = job.done_count()
            item.total_translatable_words = job.total_translatable_words
            item.translated_words = job.translated_words()
            if job.status == "completed":
                item.state = "completed"
                item.error = None
            elif job.status == "cancelled":
                item.state = "cancelled"
                item.error = None
            else:
                item.state = "failed"
                if job.status == "error":
                    item.error = job.error or "The translation failed."
                else:
                    item.error = job.error or (
                        "Some blocks of this document could not be translated."
                    )
            await self._publish_item(batch, item)
            await self._persist_batch_state(batch)
        except asyncio.CancelledError:
            raise
        except JobError as exc:
            item.state = "failed"
            item.error = exc.message
            await self._publish_item(batch, item)
            await self._persist_batch_state(batch)
        except Exception:  # noqa: BLE001
            logger.exception("Unexpected failure for queue item %s", item.id)
            item.state = "failed"
            item.error = "This document failed unexpectedly."
            await self._publish_item(batch, item)
            await self._persist_batch_state(batch)

    async def _finalize_batch(self, batch: Batch) -> None:
        completed = sum(1 for item in batch.items if item.state == "completed")
        failed = sum(1 for item in batch.items if item.state == "failed")
        cancelled = sum(1 for item in batch.items if item.state == "cancelled")
        if batch.cancel_requested or cancelled:
            status = "cancelled"
        elif completed == len(batch.items):
            status = "completed"
        elif completed > 0:
            status = "partial"
        else:
            status = "error"
        error: str | None = None
        if status == "partial":
            error = f"{failed} of {len(batch.items)} documents failed."
        elif status == "error":
            first = next((item.error for item in batch.items if item.error), None)
            error = first or "No documents could be completed."
        batch.status = status
        batch.error = error
        batch.updated_at = utc_now()
        try:
            await asyncio.to_thread(
                self.history.update_batch,
                batch.id,
                status=status,
                error=error,
                documents=self._documents_payload(batch),
            )
        except Exception:
            logger.exception("Could not save final queue state for %s", batch.id)
        await self._publish_done(batch)
        if batch.bus is not None:
            await batch.bus.close()

    async def _wait_item_terminal(self, item: BatchItem, timeout: float = 3.0) -> None:
        deadline = asyncio.get_running_loop().time() + timeout
        while item.state in ("queued", "parsing", "translating"):
            if asyncio.get_running_loop().time() >= deadline:
                break
            await asyncio.sleep(0.05)

    async def _wait_batch_finished(self, batch: Batch, timeout: float = 5.0) -> None:
        task = batch.task
        if task is None:
            return
        try:
            await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            pass
        except Exception:
            pass

    async def cancel_item(self, batch_id: str, item_id: str) -> Batch:
        batch = self.get_batch(batch_id)
        if batch is None:
            raise BatchNotFoundError()
        item = self._find_item(batch, item_id)
        if item is None:
            raise JobNotFoundError("Document not found in this queue.")
        if item.state == "completed":
            raise BatchConflictError("This document is already complete.")
        if item.state in ("failed", "cancelled"):
            return batch
        item.cancel_requested = True
        if item.state == "queued":
            item.state = "cancelled"
            item.error = None
            await self._publish_item(batch, item)
            await self._persist_batch_state(batch)
        elif item.state == "parsing":
            await self._publish_item(batch, item)
        elif item.state == "translating" and item.job_id:
            await self.jobs.cancel(item.job_id)
        await self._wait_item_terminal(item)
        return batch

    async def cancel_batch(self, batch_id: str) -> Batch:
        batch = self.get_batch(batch_id)
        if batch is None:
            raise BatchNotFoundError()
        if batch.task is None or batch.task.done():
            if batch.status == "running":
                await self._finalize_batch(batch)
            return batch
        batch.cancel_requested = True
        for item in batch.items:
            if item.state == "queued":
                item.state = "cancelled"
                item.error = None
                item.cancel_requested = True
                await self._publish_item(batch, item)
            elif item.state == "parsing":
                item.cancel_requested = True
            elif item.state == "translating":
                item.cancel_requested = True
                if item.job_id:
                    await self.jobs.cancel(item.job_id)
        await self._wait_batch_finished(batch)
        return batch

    def retry(self, batch_id: str, item_ids: list[str] | None = None) -> Batch:
        batch = self.get_batch(batch_id)
        if batch is None:
            raise BatchNotFoundError()
        if batch.task is not None and not batch.task.done():
            raise BatchConflictError(
                "The queue is still running. Wait for it to finish or cancel it first."
            )
        if item_ids is not None:
            requested = list(dict.fromkeys(item_ids))
            targets: list[BatchItem] = []
            for item_id in requested:
                item = self._find_item(batch, item_id)
                if item is None:
                    raise JobError(f"Unknown document in this queue: {item_id}.")
                if item.state in ("failed", "cancelled"):
                    targets.append(item)
            if not targets:
                raise JobError("The selected documents are not failed or cancelled.")
        else:
            targets = [
                item for item in batch.items if item.state in ("failed", "cancelled")
            ]
            if not targets:
                raise JobError("There are no failed documents to retry.")
        self.jobs.resolve_effective(batch.settings)
        for item in targets:
            item.state = "queued"
            item.error = None
            item.cancel_requested = False
        batch.cancel_requested = False
        batch.error = None
        batch.status = "running"
        self.history.update_batch(
            batch.id,
            status="running",
            error=None,
            documents=self._documents_payload(batch),
        )
        self._begin_run(batch, [item.id for item in targets])
        return batch

    async def wait(self, batch_id: str, timeout: float = 5.0) -> Batch | None:
        batch = self.get_batch(batch_id)
        if batch is not None:
            await self._wait_batch_finished(batch, timeout=timeout)
        return batch

    def combined_export(
        self, batch_id: str
    ) -> tuple[ParsedDocument, list[OutputBlock]]:
        """Build one ordered document from every completed document in the queue."""
        record = self.history.get_batch(batch_id)
        if record is None:
            raise BatchNotFoundError()
        batch = self._batch_from_record(record)
        blocks: list[Block] = []
        outputs: list[OutputBlock] = []
        completed = [item for item in batch.items if item.state == "completed"]
        if not completed:
            raise JobError(
                "No completed documents are available to export yet.",
                status_code=409,
            )
        word_count = 0
        char_count = 0
        table_count = 0
        translatable = 0
        for order, item in enumerate(completed):
            if not item.history_id:
                continue
            record = self.history.get(item.history_id)
            if record is None:
                continue
            document = ParsedDocument.model_validate(record["document"])
            item_outputs = [
                OutputBlock.model_validate(entry) for entry in record["output_blocks"]
            ]
            if len(document.blocks) != len(item_outputs):
                continue
            prefix = f"batch{order}"
            heading_text = (
                record.get("title")
                or document.title
                or item.title
                or item.filename
                or f"Document {order + 1}"
            )
            heading = Block(
                id=f"{prefix}-document-heading",
                type="heading",
                text=str(heading_text),
                level=1,
                translatable=False,
            )
            heading_output = OutputBlock(
                **heading.model_dump(mode="json"),
                status="kept",
                error=None,
            )
            # A document's opening title already serves as its batch heading.
            # Compare both languages because the saved title may be either the
            # original title or a title edited after translation.
            title_key = " ".join(str(heading_text).split()).casefold()
            first_source = document.blocks[0] if document.blocks else None
            first_output = item_outputs[0] if item_outputs else None
            has_title_heading = (
                first_source is not None
                and first_source.type == "heading"
                and title_key in {
                    " ".join((first_source.text or "").split()).casefold(),
                    " ".join((first_output.text or "").split()).casefold()
                    if first_output.status == "done" else "",
                }
            )
            if not has_title_heading:
                blocks.append(heading)
                outputs.append(heading_output)
            for source_block, output_block in zip(document.blocks, item_outputs):
                blocks.append(
                    source_block.model_copy(update={"id": f"{prefix}-{source_block.id}"})
                )
                outputs.append(
                    output_block.model_copy(update={"id": f"{prefix}-{output_block.id}"})
                )
                if needs_translation(source_block):
                    translatable += 1
                if source_block.type == "table":
                    table_count += 1
            word_count += document.metadata.word_count
            char_count += document.metadata.char_count
        if not blocks:
            raise JobError(
                "No completed documents are available to export yet.",
                status_code=409,
            )
        combined = ParsedDocument(
            format="md",
            filename=None,
            title=batch.title,
            blocks=blocks,
            metadata=DocumentMetadata(
                format_label="Combined documents",
                page_count=None,
                page_count_estimated=False,
                word_count=word_count,
                char_count=char_count,
                block_count=len(blocks),
                translatable_block_count=translatable,
                table_count=table_count,
                encoding="utf-8",
            ),
            warnings=[],
            default_export="md",
        )
        return combined, outputs


def _language_codes() -> set[str]:
    from app.languages import LANGUAGE_MAP

    return set(LANGUAGE_MAP.keys())
