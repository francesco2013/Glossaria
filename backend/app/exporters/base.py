"""Exporter registry and the shared export pipeline."""

from __future__ import annotations

import html
from dataclasses import dataclass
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
) -> tuple[bytes, str, str]:
    """Validate completeness/structure and export. Returns (data, extension, media_type)."""
    format_key = (format_key or "").lower().lstrip(".")
    spec = get_exporter(format_key)
    if spec is None:
        supported = ", ".join(available_exporters())
        raise ExporterError(f"Unsupported export format '{format_key}'. Choose one of: {supported}.")
    if len(document.blocks) != len(output_blocks):
        raise ExporterError(
            "The translated block list does not match the original document. Reload the document and try again."
        )
    for source, output in zip(document.blocks, output_blocks):
        if source.id != output.id or source.type != output.type:
            raise ExporterError(
                "The translated document structure does not match the original. Reload the document and try again."
            )
    incomplete = [
        index
        for index, block in enumerate(output_blocks)
        if block.translatable and block.status not in ("done", "kept")
    ]
    if incomplete:
        count = len(incomplete)
        raise ExporterError(
            f"{count} block(s) are not translated yet. Finish the translation or retry the failed blocks "
            "before exporting.",
            code="incomplete",
            block_indices=incomplete[:20],
        )
    ctx = ExportContext(
        format=format_key,
        blocks=output_blocks,
        document=document,
        title=(title or document.title or "Translated document").strip()[:250],
        target_language=target_language or "",
    )
    return spec.func(ctx), spec.extension, spec.media_type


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
