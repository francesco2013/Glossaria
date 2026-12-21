"""Glossaria FastAPI application: parsing, providers, streaming translation, export, history."""

from __future__ import annotations

# Telemetry guard — this side-effect import must stay ahead of FastAPI, parsers,
# RapidOCR, and ONNX Runtime. Importing ``app`` executes app/__init__.py, which
# exports ORT_DISABLE_TELEMETRY and calls onnxruntime.disable_telemetry_events().
from app import telemetry as _telemetry

_telemetry.disable_onnxruntime_telemetry()

import asyncio
import inspect
import json
import logging
import re
from contextlib import asynccontextmanager
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config import CORS_ORIGINS, MAX_TEXT_CHARS, MAX_UPLOAD_BYTES, get_config_path, get_database_path, get_frontend_dist
from app.exporters import ExporterError, available_exporters, export_document
from app.formats import DEFAULT_EXPORT, EXPORT_FORMATS, INPUT_FORMATS
from app.languages import LANGUAGES, STYLES
from app.models import (
    BatchRetryRequest,
    CreateJobRequest,
    ExportRequest,
    HistoryUpdate,
    OutputBlock,
    ParsedDocument,
    ProviderTestRequest,
    ProviderUpdate,
    RetryRequest,
    TranslationSettings,
)
from app.parsers import ParserError, UnsupportedFormatError, parse_bytes, parse_pasted_text, registered_formats
from app.services.history import HistoryStore
from app.services.jobs import (
    BatchConflictError,
    BatchManager,
    BatchNotFoundError,
    JobConflictError,
    JobError,
    JobManager,
    JobNotFoundError,
    StagedUpload,
)
from app.services.parse_jobs import ParseJobManager
from app.services.sources import SourceStore
from app.translators.providers import (
    PRESETS,
    ProviderConfigError,
    ProviderError,
    ProviderStore,
    fetch_models,
    test_connection,
)

logger = logging.getLogger("glossaria")

_PASTE_HINTS = {"auto", "txt", "text", "plain", "md", "markdown"}


def _sanitize_upload_name(filename: str | None) -> str:
    raw = (filename or "").replace("\\", "/").replace("\x00", "")
    name = PurePosixPath(raw).name.strip()
    return name[:255]


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^\w\s.-]+", "", value, flags=re.UNICODE)
    cleaned = re.sub(r"[\s_]+", "-", cleaned).strip("-.")
    return cleaned[:70] or "translation"


def _safe_download_name(title: str, target_language: str | None, extension: str) -> tuple[str, str]:
    lang = re.sub(r"[^A-Za-z0-9-]", "", target_language or "") or "translated"
    name = f"{_slugify(title)}-{lang}.{extension}"
    fallback = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-.") or f"glossaria-translation.{extension}"
    return fallback, name


def create_app(
    history_store: HistoryStore | None = None,
    provider_store: ProviderStore | None = None,
) -> FastAPI:
    history = history_store or HistoryStore(get_database_path())
    providers = provider_store or ProviderStore(get_config_path())
    sources = SourceStore(Path(history.path).resolve().parent / "sources")
    parse_jobs = ParseJobManager(sources)
    manager = JobManager(history, providers, sources)
    batches = BatchManager(history, providers, sources, manager)

    def _setup_state() -> dict[str, Any]:
        """First-run guide state plus the exact local paths used for storage."""
        config_path = Path(providers.path).resolve()
        database_path = Path(history.path).resolve()
        return {
            "completed": providers.is_onboarding_complete(),
            "data_dir": str(config_path.parent),
            "config_file": str(config_path),
            "database_file": str(database_path),
        }

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        try:
            interrupted = history.mark_interrupted()
            if interrupted:
                logger.info("Marked %s interrupted translation(s) from a previous run as cancelled.", interrupted)
        except Exception:
            logger.exception("Could not mark interrupted translations")
        try:
            interrupted_batches = history.mark_interrupted_batches()
            if interrupted_batches:
                logger.info(
                    "Marked %s interrupted document queue(s) from a previous run as cancelled.",
                    interrupted_batches,
                )
        except Exception:
            logger.exception("Could not mark interrupted document queues")
        try:
            removed = sources.cleanup_staging(retained=history.retained_batch_sources())
            if removed:
                logger.info("Removed %s stale staged upload(s).", removed)
        except Exception:
            logger.exception("Could not clean up staged uploads")
        yield

    # FastAPI >= 0.168 can auto-configure OpenTelemetry exporters from the
    # environment (FASTAPI_OTEL_AUTO_CONFIGURE). Glossaria is local-first, so
    # explicitly disable all of its optional telemetry, including auto-export,
    # when the installed FastAPI supports the telemetry argument.
    fastapi_telemetry_options: dict[str, Any] = {}
    try:
        if "telemetry" in inspect.signature(FastAPI).parameters:
            fastapi_telemetry_options["telemetry"] = {
                "tracing": False,
                "metrics": False,
                "logs": False,
                "operation_spans": False,
                "auto_configure": False,
            }
    except (TypeError, ValueError):
        fastapi_telemetry_options = {}

    application = FastAPI(
        title="Glossaria",
        description="Local-first universal document parser and translator.",
        version=__version__,
        lifespan=lifespan,
        **fastapi_telemetry_options,
    )
    application.state.history = history
    application.state.providers = providers
    application.state.manager = manager
    application.state.batches = batches
    application.state.sources = sources

    application.add_middleware(
        CORSMiddleware,
        allow_origins=CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    @application.exception_handler(RequestValidationError)
    async def _validation_handler(_request: Request, exc: RequestValidationError):
        # Never echo raw input values (provider API keys may be in the body).
        errors = []
        for error in exc.errors():
            errors.append(
                {
                    "loc": ".".join(str(part) for part in error.get("loc", [])),
                    "msg": error.get("msg", "Invalid value"),
                    "type": error.get("type", "value_error"),
                }
            )
        message = "Invalid request"
        if errors:
            message = f"Invalid request: {errors[0]['loc']}: {errors[0]['msg']}"
        return JSONResponse(status_code=422, content={"detail": errors, "message": message})

    # ------------------------------------------------------------------
    # Meta / static catalogs
    # ------------------------------------------------------------------
    @application.get("/api/health")
    async def health() -> dict[str, Any]:
        return {"status": "ok", "version": __version__}

    @application.get("/api/languages")
    async def languages() -> dict[str, Any]:
        return {
            "languages": [{"code": lang.code, "name": lang.name, "native": lang.native} for lang in LANGUAGES],
            "styles": STYLES,
        }

    @application.get("/api/formats")
    async def formats() -> dict[str, Any]:
        return {
            "input": INPUT_FORMATS,
            "exports": EXPORT_FORMATS,
            "defaults": DEFAULT_EXPORT,
            "registered_parsers": registered_formats(),
            "registered_exporters": available_exporters(),
        }

    # ------------------------------------------------------------------
    # First-run setup guide
    # ------------------------------------------------------------------
    @application.get("/api/setup")
    async def get_setup() -> dict[str, Any]:
        return _setup_state()

    @application.post("/api/setup/complete")
    async def complete_setup() -> dict[str, Any]:
        try:
            providers.set_onboarding_complete(True)
        except OSError as exc:
            raise HTTPException(
                status_code=500,
                detail="Could not save the setup state to the local configuration file.",
            ) from exc
        return _setup_state()

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------
    async def _read_upload(upload: UploadFile) -> bytes:
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = await upload.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_UPLOAD_BYTES:
                limit_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
                raise HTTPException(
                    status_code=413,
                    detail=f"The file is too large. The maximum upload size is {limit_mb} MB.",
                )
            chunks.append(chunk)
        return b"".join(chunks)

    @application.post("/api/parse")
    async def parse_endpoint(
        file: UploadFile | None = File(default=None),
        text: str | None = Form(default=None),
        format_hint: str = Form(default="auto"),
    ) -> dict[str, Any]:
        try:
            if file is not None:
                filename = _sanitize_upload_name(file.filename)
                data = await _read_upload(file)
                await file.close()
                if not data:
                    raise HTTPException(status_code=400, detail="The uploaded file is empty.")
                try:
                    document = await asyncio.to_thread(parse_bytes, data, filename or "upload")
                except UnsupportedFormatError as exc:
                    raise HTTPException(status_code=415, detail=str(exc)) from exc
                except ParserError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                document.source_id = await asyncio.to_thread(sources.stage, data)
                return document.model_dump(mode="json")
            if text is not None:
                if not text.strip():
                    raise HTTPException(status_code=400, detail="Paste some text before parsing.")
                if len(text) > MAX_TEXT_CHARS:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Pasted text is too long (maximum {MAX_TEXT_CHARS:,} characters).",
                    )
                hint = (format_hint or "auto").strip().lower()
                if hint not in _PASTE_HINTS:
                    raise HTTPException(
                        status_code=400,
                        detail="format_hint must be one of: auto, text, markdown.",
                    )
                normalized_hint = {"plain": "txt", "text": "txt", "markdown": "md"}.get(hint, hint)
                try:
                    document = await asyncio.to_thread(parse_pasted_text, text, normalized_hint)
                except ParserError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from exc
                document.source_id = await asyncio.to_thread(sources.stage, text.encode("utf-8"))
                return document.model_dump(mode="json")
            raise HTTPException(status_code=400, detail="Provide a file to upload or text to paste.")
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected failure while parsing a document")
            raise HTTPException(
                status_code=500,
                detail=f"The document could not be parsed because of an unexpected error ({type(exc).__name__}).",
            ) from exc


    @application.post("/api/parse/jobs")
    async def create_parse_job(
        file: UploadFile = File(...),
    ) -> dict[str, Any]:
        filename = _sanitize_upload_name(file.filename)
        data = await _read_upload(file)
        await file.close()
        if not data:
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")
        job = parse_jobs.create_job(data, filename or "upload")
        return job.snapshot(include_document=False)

    @application.get("/api/parse/jobs/{job_id}")
    async def get_parse_job(job_id: str) -> dict[str, Any]:
        job = parse_jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Parse job not found.")
        return job.snapshot(include_document=True)

    @application.post("/api/parse/jobs/{job_id}/cancel")
    async def cancel_parse_job(job_id: str) -> dict[str, Any]:
        job = parse_jobs.cancel(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Parse job not found.")
        return job.snapshot(include_document=False)

    @application.get("/api/parse/jobs/{job_id}/events")
    async def parse_job_events(job_id: str, request: Request):
        job = parse_jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Parse job not found.")

        async def event_generator():
            try:
                async for chunk in job.stream_events():
                    if await request.is_disconnected():
                        break
                    yield chunk
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("SSE stream failed for parse job %s", job_id)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # ------------------------------------------------------------------
    # Providers / API keys
    # ------------------------------------------------------------------
    @application.get("/api/providers")
    async def get_providers() -> dict[str, Any]:
        return providers.public_state()

    @application.put("/api/providers/{provider_id}")
    async def update_provider(provider_id: str, payload: ProviderUpdate) -> dict[str, Any]:
        try:
            providers.update(
                provider_id,
                base_url=payload.base_url,
                model=payload.model,
                api_key=payload.api_key,
                clear_api_key=payload.clear_api_key,
            )
        except ProviderConfigError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        return providers.public_state()

    @application.post("/api/providers/{provider_id}/activate")
    async def activate_provider(provider_id: str) -> dict[str, Any]:
        try:
            providers.activate(provider_id)
        except ProviderConfigError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        return providers.public_state()

    @application.post("/api/providers/{provider_id}/test")
    async def test_provider(provider_id: str, payload: ProviderTestRequest) -> dict[str, Any]:
        if provider_id not in PRESETS:
            raise HTTPException(status_code=404, detail=f"Unknown provider '{provider_id}'.")
        try:
            effective = providers.build_effective(
                provider_id,
                base_url=payload.base_url,
                model=payload.model,
                api_key=payload.api_key,
            )
        except ProviderConfigError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        result = await test_connection(effective)
        result.pop("models", None)
        return result

    @application.post("/api/providers/{provider_id}/models")
    async def provider_models(provider_id: str, payload: ProviderTestRequest) -> dict[str, Any]:
        if provider_id not in PRESETS:
            raise HTTPException(status_code=404, detail=f"Unknown provider '{provider_id}'.")
        try:
            effective = providers.build_effective(
                provider_id,
                base_url=payload.base_url,
                model=payload.model,
                api_key=payload.api_key,
            )
        except ProviderConfigError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        preset = effective.preset
        fallback = list(preset.models)
        if preset.api_key_required and not effective.api_key:
            return {
                "models": fallback,
                "source": "fallback",
                "warning": f"Add an API key for {preset.name} to load live models. Showing suggested models.",
            }
        try:
            models = await fetch_models(effective, timeout=20.0)
        except ProviderError as exc:
            return {"models": fallback, "source": "fallback", "warning": exc.message}
        return {"models": models, "source": "live", "warning": None}

    # ------------------------------------------------------------------
    # Translation jobs
    # ------------------------------------------------------------------
    @application.post("/api/jobs")
    async def create_job(payload: CreateJobRequest) -> dict[str, Any]:
        try:
            job = manager.create_job(payload)
        except JobError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except ProviderError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        return job.summary()

    @application.get("/api/jobs/{job_id}")
    async def get_job(job_id: str) -> dict[str, Any]:
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Translation job not found.")
        return job.summary()

    @application.post("/api/jobs/{job_id}/cancel")
    async def cancel_job(job_id: str) -> dict[str, Any]:
        try:
            await manager.cancel(job_id)
        except JobNotFoundError as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        job = await manager.wait(job_id, timeout=4.0)
        return job.summary() if job is not None else {"job_id": job_id, "status": "cancelled"}

    @application.post("/api/jobs/{job_id}/retry")
    async def retry_job(job_id: str, payload: RetryRequest) -> dict[str, Any]:
        try:
            job = manager.retry(job_id, payload)
        except JobNotFoundError as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        except JobConflictError as exc:
            raise HTTPException(status_code=409, detail=exc.message) from exc
        except JobError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return job.summary()

    @application.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str, request: Request, after: int = Query(default=0, ge=0)):
        job = manager.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Translation job not found.")
        bus = job.bus
        if bus is None and job.status == "running":
            raise HTTPException(status_code=409, detail="This translation is not currently streaming.")

        async def event_generator():
            if bus is None:
                # The durable record supplies a terminal snapshot when a replay
                # stream has been evicted or was lost on server restart.
                event = {
                    "type": "done", "job_id": job.id, "status": job.status,
                    "error": job.error, "translated_blocks": job.done_count(),
                    "total_translatable_blocks": len(job.translatable_indices),
                    "translated_words": job.translated_words(),
                    "total_translatable_words": job.total_translatable_words,
                    "progress_percent": job.progress_percent(),
                    "block_updates": [
                        {"block_index": index, "block": block.model_dump(mode="json")}
                        for index, block in enumerate(job.output_blocks)
                    ],
                }
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                return
            try:
                async for chunk in bus.stream(after=after):
                    if await request.is_disconnected():
                        break
                    yield chunk
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("SSE stream failed for job %s", job_id)

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache, no-transform",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    # ------------------------------------------------------------------
    # Document queues (multi-document batches)
    # ------------------------------------------------------------------
    @application.post("/api/batches")
    async def create_batch(
        files: list[UploadFile] = File(...),
        settings: str = Form(...),
        title: str | None = Form(default=None),
    ) -> dict[str, Any]:
        if not files:
            raise HTTPException(status_code=400, detail="Select at least one document.")
        if len(files) > 50:
            raise HTTPException(
                status_code=400,
                detail="A queue can contain at most 50 documents.",
            )
        try:
            parsed_settings = TranslationSettings.model_validate_json(settings)
        except Exception as exc:  # noqa: BLE001 - safe, never echo raw values
            raise HTTPException(
                status_code=400,
                detail="The translation settings are invalid. Choose your languages again.",
            ) from exc
        uploads: list[tuple[str, StagedUpload]] = []
        committed = False
        try:
            # Stage one file at a time instead of retaining the entire upload
            # queue in RAM (up to 50 potentially large files).
            for upload in files:
                filename = _sanitize_upload_name(upload.filename) or "upload"
                data = await _read_upload(upload)
                if not data:
                    raise HTTPException(
                        status_code=400,
                        detail=f"'{filename}' is empty. Remove it and try again.",
                    )
                source_id = await asyncio.to_thread(sources.stage, data)
                uploads.append((filename, StagedUpload(source_id, len(data))))
                await upload.close()
                del data
            batch = batches.create_batch(uploads, parsed_settings, title)
            committed = True
        except HTTPException:
            raise
        except JobError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except ProviderError as exc:
            raise HTTPException(status_code=400, detail=exc.message) from exc
        except Exception as exc:
            logger.exception("Unexpected failure while staging queue uploads")
            raise HTTPException(status_code=500, detail="The selected documents could not be read.") from exc
        finally:
            for upload in files:
                await upload.close()
            if not committed:
                for _, staged in uploads:
                    await asyncio.to_thread(sources.discard_staged, staged.source_id)
        return batch.summary()

    @application.get("/api/batches/{batch_id}")
    async def get_batch(batch_id: str) -> dict[str, Any]:
        batch = batches.get_batch(batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="Document queue not found.")
        return batch.summary()

    @application.post("/api/batches/{batch_id}/cancel")
    async def cancel_batch(batch_id: str) -> dict[str, Any]:
        try:
            await batches.cancel_batch(batch_id)
        except BatchNotFoundError as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        batch = await batches.wait(batch_id, timeout=4.0)
        return batch.summary() if batch is not None else {"batch_id": batch_id, "status": "cancelled"}

    @application.post("/api/batches/{batch_id}/documents/{item_id}/cancel")
    async def cancel_batch_item(batch_id: str, item_id: str) -> dict[str, Any]:
        try:
            await batches.cancel_item(batch_id, item_id)
        except BatchNotFoundError as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        except JobNotFoundError as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        except BatchConflictError as exc:
            raise HTTPException(status_code=409, detail=exc.message) from exc
        batch = batches.get_batch(batch_id)
        assert batch is not None
        return batch.summary()

    @application.post("/api/batches/{batch_id}/retry")
    async def retry_batch(
        batch_id: str, payload: BatchRetryRequest | None = None
    ) -> dict[str, Any]:
        try:
            batch = batches.retry(batch_id, payload.item_ids if payload else None)
        except BatchNotFoundError as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        except BatchConflictError as exc:
            raise HTTPException(status_code=409, detail=exc.message) from exc
        except JobError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return batch.summary()

    @application.post("/api/batches/{batch_id}/documents/{item_id}/retry")
    async def retry_batch_item(batch_id: str, item_id: str) -> dict[str, Any]:
        try:
            batch = batches.retry(batch_id, [item_id])
        except BatchNotFoundError as exc:
            raise HTTPException(status_code=404, detail=exc.message) from exc
        except BatchConflictError as exc:
            raise HTTPException(status_code=409, detail=exc.message) from exc
        except JobError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return batch.summary()

    @application.get("/api/batches/{batch_id}/events")
    async def batch_events(
        batch_id: str, request: Request, after: int = Query(default=0, ge=0)
    ):
        batch = batches.get_batch(batch_id)
        if batch is None:
            raise HTTPException(status_code=404, detail="Document queue not found.")
        bus = batch.bus
        headers = {
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        }

        if bus is None:
            async def snapshot_generator():
                summary = batch.summary()
                yield f"data: {json.dumps({'type': 'batch', 'batch_id': batch_id, 'summary': summary}, ensure_ascii=False)}\n\n"
                if batch.status != "running":
                    done = {
                        "type": "done",
                        "batch_id": batch_id,
                        "status": batch.status,
                        "error": batch.error,
                        "summary": summary,
                    }
                    yield f"data: {json.dumps(done, ensure_ascii=False)}\n\n"

            return StreamingResponse(
                snapshot_generator(), media_type="text/event-stream", headers=headers
            )

        async def event_generator():
            try:
                async for chunk in bus.stream(after=after):
                    if await request.is_disconnected():
                        break
                    yield chunk
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("SSE stream failed for document queue %s", batch_id)

        return StreamingResponse(
            event_generator(), media_type="text/event-stream", headers=headers
        )

    # ------------------------------------------------------------------
    # History
    # ------------------------------------------------------------------
    @application.get("/api/history")
    async def list_history(
        q: str | None = Query(default=None, max_length=300),
        limit: int = Query(default=30, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        items, total = history.list(q, limit=limit, offset=offset)
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    @application.get("/api/history/{record_id}")
    async def get_history(record_id: str) -> dict[str, Any]:
        record = history.get(record_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Translation not found.")
        return record

    @application.patch("/api/history/{record_id}")
    async def update_history(record_id: str, payload: HistoryUpdate) -> dict[str, Any]:
        if manager.is_running(record_id):
            raise HTTPException(
                status_code=409,
                detail="The translation is still running. Wait for it to finish before editing blocks.",
            )
        job = manager.get(record_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Translation not found.")
        if payload.title is not None:
            cleaned_title = payload.title.strip()
            if not cleaned_title:
                raise HTTPException(status_code=400, detail="Title cannot be empty.")
            if len(cleaned_title) > 250:
                raise HTTPException(status_code=400, detail="Title is too long (maximum 250 characters).")
        if payload.output_blocks is not None:
            if len(payload.output_blocks) != len(job.document.blocks):
                raise HTTPException(
                    status_code=400,
                    detail="The edited block list does not match this translation's structure.",
                )
            for source, existing, incoming in zip(job.document.blocks, job.output_blocks, payload.output_blocks):
                if source.id != incoming.id or source.type != incoming.type:
                    raise HTTPException(
                        status_code=400,
                        detail="The edited block list does not match this translation's structure.",
                    )
                if source.type == "table" and existing.status == "done":
                    if [len(row) for row in (incoming.rows or [])] != [len(row) for row in (source.rows or [])]:
                        raise HTTPException(status_code=400, detail="Edited tables must retain their original row and column layout.")
        # Apply only editable content (text/rows of completed blocks) in memory, then persist.
        manager.apply_client_edit(record_id, payload.output_blocks, payload.title)
        updated = history.update(
            record_id,
            output_blocks=job.output_blocks if payload.output_blocks is not None else None,
            title=payload.title,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Translation not found.")
        record = history.get(record_id)
        assert record is not None
        return {
            "ok": True,
            "id": record_id,
            "title": record["title"],
            "status": record["status"],
            "updated_at": record["updated_at"],
        }

    @application.delete("/api/history/{record_id}")
    async def delete_history(record_id: str) -> dict[str, Any]:
        record = history.get(record_id)
        if record is None:
            raise HTTPException(status_code=404, detail="Translation not found.")
        manager.forget(record_id)
        history.delete(record_id)
        await asyncio.to_thread(sources.delete, record_id)
        return {"ok": True, "id": record_id}

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------
    @application.post("/api/export")
    async def export_endpoint(payload: ExportRequest) -> Response:
        document = payload.document
        output_blocks = payload.output_blocks
        target_language = payload.target_language
        title = payload.title
        source_bytes: bytes | None = None
        if payload.batch_id:
            try:
                document, output_blocks = await asyncio.to_thread(
                    batches.combined_export, payload.batch_id
                )
            except BatchNotFoundError as exc:
                raise HTTPException(status_code=404, detail=exc.message) from exc
            except JobError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
            batch = batches.get_batch(payload.batch_id)
            if batch is not None:
                title = title or batch.title
                target_language = target_language or batch.settings.target_language
            source_bytes = None
        elif payload.job_id:
            record = await asyncio.to_thread(history.get, payload.job_id)
            if record is None:
                raise HTTPException(status_code=404, detail="Translation not found.")
            document = ParsedDocument.model_validate(record["document"])
            if output_blocks is None:
                output_blocks = [
                    OutputBlock.model_validate(item) for item in record["output_blocks"]
                ]
            title = title or record.get("title")
            target_language = target_language or (record.get("settings") or {}).get("target_language")
            source_bytes = await asyncio.to_thread(sources.read, payload.job_id)
        if document is None or output_blocks is None:
            raise HTTPException(
                status_code=422,
                detail="Provide job_id, or both document and output_blocks.",
            )
        notices: list[str] = []
        try:
            data, extension, media_type = await asyncio.to_thread(
                export_document,
                payload.format,
                document,
                output_blocks,
                title=title,
                target_language=target_language,
                source_bytes=source_bytes,
                notices=notices,
            )
        except ExporterError as exc:
            status = 409 if exc.code == "incomplete" else 422
            raise HTTPException(status_code=status, detail=exc.message) from exc
        except Exception as exc:  # noqa: BLE001
            logger.exception("Unexpected export failure")
            raise HTTPException(
                status_code=500,
                detail=f"Export failed because of an unexpected error ({type(exc).__name__}).",
            ) from exc
        title = (title or document.title or "Translated document").strip()
        fallback, pretty_name = _safe_download_name(title, target_language, extension)
        headers = {
            "Content-Disposition": (
                f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(pretty_name, safe="")}'
            ),
            "Content-Length": str(len(data)),
            "X-Glossaria-Filename": quote(pretty_name, safe=""),
        }
        if notices:
            headers["X-Glossaria-Notice"] = " ".join(notices)
        return Response(content=data, media_type=media_type, headers=headers)

    # ------------------------------------------------------------------
    # Frontend (production build) — mounted last so API routes win.
    # ------------------------------------------------------------------
    dist = get_frontend_dist()
    index_file = dist / "index.html"
    if dist.is_dir() and index_file.is_file():
        application.mount("/", StaticFiles(directory=str(dist), html=True), name="frontend")
    else:
        @application.get("/", include_in_schema=False)
        async def _frontend_missing() -> JSONResponse:
            return JSONResponse(
                {
                    "name": "Glossaria",
                    "version": __version__,
                    "message": "The API is running, but the frontend has not been built yet. Run ./start.sh from the project root (or `npm run build` in frontend/).",
                    "docs": "/docs",
                }
            )

    return application


app = create_app()
