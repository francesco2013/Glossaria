"""Asynchronous document parse jobs with real-time per-page OCR progress."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from app.models import ParsedDocument
from app.parsers import ParseCancelledError, ParserError, UnsupportedFormatError, parse_bytes
from app.services.sources import SourceStore

logger = logging.getLogger("glossaria.parse_jobs")

_JOB_TTL_SECONDS = 600.0
_MAX_STORED_JOBS = 64


@dataclass
class ParseJob:
    id: str
    filename: str
    size: int
    status: str = "running"  # running | done | error | cancelled
    stage: str = "reading"  # reading | ocr | finalizing | done | error | cancelled
    percent: int = 0
    current_page: int | None = None
    total_pages: int | None = None
    ocr_completed: int | None = None
    ocr_total: int | None = None
    detail: str = "Starting document processing…"
    document: ParsedDocument | None = None
    error: str | None = None
    status_code: int | None = None
    created_at: float = field(default_factory=time.monotonic)
    updated_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    _lock: threading.RLock = field(default_factory=threading.RLock, repr=False)
    _subscribers: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any] | None]]] = field(
        default_factory=list, repr=False
    )

    def snapshot(self, *, include_document: bool = True) -> dict[str, Any]:
        with self._lock:
            payload: dict[str, Any] = {
                "job_id": self.id,
                "filename": self.filename,
                "size": self.size,
                "status": self.status,
                "stage": self.stage,
                "percent": self.percent,
                "current_page": self.current_page,
                "total_pages": self.total_pages,
                "ocr_completed": self.ocr_completed,
                "ocr_total": self.ocr_total,
                "detail": self.detail,
                "error": self.error,
                "status_code": self.status_code,
            }
            if include_document and self.document is not None:
                payload["document"] = self.document.model_dump(mode="json")
            return payload

    def _notify_locked(self, event: dict[str, Any], *, close: bool = False) -> None:
        for loop, subscriber in list(self._subscribers):
            if loop.is_closed():
                continue
            try:
                loop.call_soon_threadsafe(subscriber.put_nowait, event)
                if close:
                    loop.call_soon_threadsafe(subscriber.put_nowait, None)
            except RuntimeError:
                continue
        if close:
            self._subscribers.clear()

    def update_progress(self, data: dict[str, Any]) -> None:
        with self._lock:
            if self.status != "running":
                return
            next_percent = int(data.get("percent", self.percent))
            # Monotonic percentage guard: progress never moves backwards.
            self.percent = max(self.percent, min(99, max(0, next_percent)))
            if data.get("stage"):
                self.stage = str(data["stage"])
            if data.get("detail"):
                self.detail = str(data["detail"])
            if "current_page" in data and data["current_page"] is not None:
                self.current_page = int(data["current_page"])
            if "total_pages" in data and data["total_pages"] is not None:
                self.total_pages = int(data["total_pages"])
            if "ocr_completed" in data and data["ocr_completed"] is not None:
                self.ocr_completed = int(data["ocr_completed"])
            if "ocr_total" in data and data["ocr_total"] is not None:
                self.ocr_total = int(data["ocr_total"])
            self.updated_at = time.monotonic()
            event = {
                "type": "progress",
                "job_id": self.id,
                "status": self.status,
                "stage": self.stage,
                "percent": self.percent,
                "current_page": self.current_page,
                "total_pages": self.total_pages,
                "ocr_completed": self.ocr_completed,
                "ocr_total": self.ocr_total,
                "detail": self.detail,
            }
            self._notify_locked(event, close=False)

    def mark_done(self, document: ParsedDocument) -> None:
        with self._lock:
            self.document = document
            self.status = "done"
            self.stage = "done"
            self.percent = 100
            self.detail = "Document ready."
            self.updated_at = time.monotonic()
            self.finished_at = self.updated_at
            event = {
                "type": "done",
                "job_id": self.id,
                "status": "done",
                "stage": "done",
                "percent": 100,
                "current_page": self.current_page,
                "total_pages": self.total_pages,
                "ocr_completed": self.ocr_completed,
                "ocr_total": self.ocr_total,
                "detail": self.detail,
                "document": document.model_dump(mode="json"),
            }
            self._notify_locked(event, close=True)

    def mark_error(self, message: str, *, status_code: int = 422, cancelled: bool = False) -> None:
        with self._lock:
            self.status = "cancelled" if cancelled else "error"
            self.stage = "cancelled" if cancelled else "error"
            self.error = message
            self.status_code = status_code
            self.detail = message
            self.updated_at = time.monotonic()
            self.finished_at = self.updated_at
            event = {
                "type": "error",
                "job_id": self.id,
                "status": self.status,
                "stage": self.stage,
                "percent": self.percent,
                "detail": message,
                "error": message,
                "status_code": status_code,
            }
            self._notify_locked(event, close=True)

    async def stream_events(self) -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        with self._lock:
            initial = self.snapshot(include_document=self.status == "done")
            initial_type = "done" if self.status == "done" else "error" if self.status in {"error", "cancelled"} else "progress"
            initial_event = {"type": initial_type, **initial}
            done_already = self.status != "running"
            if not done_already:
                self._subscribers.append((loop, q))
        yield f"data: {json.dumps(initial_event, ensure_ascii=False)}\n\n"
        if done_already:
            return
        try:
            while True:
                try:
                    item = await asyncio.wait_for(q.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
                    continue
                if item is None:
                    break
                yield f"data: {json.dumps(item, ensure_ascii=False)}\n\n"
        finally:
            with self._lock:
                self._subscribers = [pair for pair in self._subscribers if pair[1] is not q]


class ParseJobManager:
    """Tracks asynchronous file-parsing jobs with live progress and cancellation."""

    def __init__(self, sources: SourceStore) -> None:
        self._sources = sources
        self._jobs: dict[str, ParseJob] = {}
        self._lock = threading.Lock()

    def _prune_locked(self) -> None:
        now = time.monotonic()
        expired = [
            job_id
            for job_id, job in self._jobs.items()
            if job.finished_at is not None and (now - job.finished_at) > _JOB_TTL_SECONDS
        ]
        for job_id in expired:
            self._jobs.pop(job_id, None)
        if len(self._jobs) > _MAX_STORED_JOBS:
            finished = sorted(
                (j for j in self._jobs.values() if j.finished_at is not None),
                key=lambda j: j.finished_at or 0.0,
            )
            for job in finished[: max(0, len(self._jobs) - _MAX_STORED_JOBS)]:
                self._jobs.pop(job.id, None)

    def create_job(self, data: bytes, filename: str) -> ParseJob:
        job = ParseJob(
            id=uuid.uuid4().hex,
            filename=filename or "upload",
            size=len(data),
        )
        with self._lock:
            self._prune_locked()
            self._jobs[job.id] = job
        thread = threading.Thread(
            target=self._run_job,
            args=(job, data, filename or "upload"),
            name=f"glossaria-parse-{job.id[:8]}",
            daemon=True,
        )
        thread.start()
        return job

    def _run_job(self, job: ParseJob, data: bytes, filename: str) -> None:
        try:
            document = parse_bytes(
                data,
                filename,
                progress_cb=job.update_progress,
                cancel_event=job.cancel_event,
            )
            if job.cancel_event.is_set():
                job.mark_error("Document parsing was cancelled.", status_code=499, cancelled=True)
                return
            job.update_progress({"stage": "finalizing", "percent": 98, "detail": "Saving document source…"})
            document.source_id = self._sources.stage(data)
            job.mark_done(document)
        except ParseCancelledError as exc:
            job.mark_error(str(exc), status_code=499, cancelled=True)
        except UnsupportedFormatError as exc:
            job.mark_error(str(exc), status_code=415)
        except ParserError as exc:
            job.mark_error(str(exc), status_code=422)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected failure while parsing upload in job %s", job.id)
            job.mark_error(
                f"The document could not be parsed because of an unexpected error ({type(exc).__name__}).",
                status_code=500,
            )

    def get(self, job_id: str) -> ParseJob | None:
        with self._lock:
            return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> ParseJob | None:
        job = self.get(job_id)
        if job is None:
            return None
        job.cancel_event.set()
        return job
