"""Exporter registry and the shared export pipeline."""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from typing import Callable

from app.formats import EXPORT_FORMATS
from app.models import OutputBlock, ParsedDocument


class ExporterError(Exception):
    def __init__(self, message: str, *, code: str = "export_error", block_indices: list[int] | None = None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.block_indices = block_indices or []


@dataclass
class ExportContext:
    format: str
    blocks: list[OutputBlock]
    document: ParsedDocument
    title: str
    target_language: str
    source_bytes: bytes | None = None
    # Exports whose original extension/media type varies (for example images)
    # can set these while producing bytes.
    output_extension: str | None = None
    output_media_type: str | None = None
    notices: list[str] = field(default_factory=list)


ExporterFunc = Callable[[ExportContext], bytes]


@dataclass
class ExporterSpec:
    format_key: str
    extension: str
    media_type: str
    func: ExporterFunc


_EXPORTERS: dict[str, ExporterSpec] = {}

_EXPORT_META = {item["id"]: item for item in EXPORT_FORMATS}


def register_exporter(format_key: str):
    def decorator(func: ExporterFunc) -> ExporterFunc:
        meta = _EXPORT_META.get(format_key)
        _EXPORTERS[format_key] = ExporterSpec(
            format_key=format_key,
            extension=meta["extension"] if meta else format_key,
            media_type=meta["mime"] if meta else "application/octet-stream",
            func=func,
        )
        return func

    return decorator


def get_exporter(format_key: str) -> ExporterSpec | None:
    return _EXPORTERS.get(format_key)


def available_exporters() -> list[str]:
    return sorted(_EXPORTERS)


def export_document(
    format_key: str,
    document: ParsedDocument,
    output_blocks: list[OutputBlock],
    *,
    title: str | None = None,
    target_language: str | None = None,
    source_bytes: bytes | None = None,
    notices: list[str] | None = None,
) -> tuple[bytes, str, str]:
    """Validate structure and export. Returns (data, extension, media_type).

    Partially translated documents are allowed: blocks that are not `done`
    retain their original text so an export always contains the full document.
    """
    format_key = (format_key or "").lower().lstrip(".")
    spec = get_exporter(format_key)
    if spec is None:
        supported = ", ".join(available_exporters())
        raise ExporterError(f"Unsupported export format '{format_key}'. Choose one of: {supported}.")
    if len(document.blocks) != len(output_blocks):
        raise ExporterError(
            "The translated block list does not match the original document. Reload the document and try again."
        )
    resolved: list[OutputBlock] = []
    for source, output in zip(document.blocks, output_blocks):
        if source.id != output.id or source.type != output.type:
            raise ExporterError(
                "The translated document structure does not match the original. Reload the document and try again."
            )
        # Avoid serializing large source tables/text only to replace their
        # contents with the translated values immediately afterwards.
        data = source.model_dump(mode="json", exclude={"text", "rows"})
        data["text"] = source.text
        data["rows"] = source.rows
        if output.status == "done":
            if source.type == "table" and output.rows is not None:
                data["rows"] = output.rows
            elif source.type != "table":
                data["text"] = output.text
        data["status"] = output.status
        data["error"] = output.error
        resolved.append(OutputBlock.model_validate(data))
    ctx = ExportContext(
        format=format_key,
        blocks=resolved,
        document=document,
        title=(title or document.title or "Translated document").strip()[:250],
        target_language=target_language or "",
        source_bytes=source_bytes,
        notices=notices if notices is not None else [],
    )
    return (
        spec.func(ctx),
        ctx.output_extension or spec.extension,
        ctx.output_media_type or spec.media_type,
    )


def _esc(value: str) -> str:
    return html.escape(value or "", quote=True)


__all__ = [
    "ExporterError",
    "ExportContext",
    "ExporterSpec",
    "available_exporters",
    "export_document",
    "get_exporter",
    "register_exporter",
]
