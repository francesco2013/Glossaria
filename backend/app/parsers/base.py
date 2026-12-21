"""Parser registry and the shared parse pipeline."""

from __future__ import annotations

import math
import re
import contextvars
import threading
from dataclasses import dataclass, field
from pathlib import PurePath
from typing import Any, Callable

from app.formats import DEFAULT_EXPORT, EXTENSION_TO_PARSER, FORMAT_LABELS, PARSER_EXTENSIONS
from app.languages import detect_language_details
from app.models import Block, DocumentMetadata, ParsedDocument, TranslationSettings


class ParserError(Exception):
    """A user-facing parsing failure with a clear, actionable message."""


class UnsupportedFormatError(ParserError):
    """Raised when no parser is registered for a file extension."""


class ParseCancelledError(ParserError):
    """Raised when a document parse job is cancelled by the user."""


ParseProgressCallback = Callable[[dict[str, Any]], None]

_PARSE_PROGRESS_CB: contextvars.ContextVar[ParseProgressCallback | None] = contextvars.ContextVar(
    "glossaria_parse_progress_cb", default=None
)
_PARSE_CANCEL_EVENT: contextvars.ContextVar[threading.Event | None] = contextvars.ContextVar(
    "glossaria_parse_cancel_event", default=None
)


def report_parse_progress(
    *,
    stage: str,
    percent: int,
    detail: str,
    current_page: int | None = None,
    total_pages: int | None = None,
    ocr_completed: int | None = None,
    ocr_total: int | None = None,
) -> None:
    """Emit a progress update for the active parse operation, if a listener is attached."""
    cb = _PARSE_PROGRESS_CB.get()
    if cb is None:
        return
    payload: dict[str, Any] = {
        "stage": stage,
        "percent": max(0, min(100, int(percent))),
        "detail": detail,
    }
    if current_page is not None:
        payload["current_page"] = int(current_page)
    if total_pages is not None:
        payload["total_pages"] = int(total_pages)
    if ocr_completed is not None:
        payload["ocr_completed"] = int(ocr_completed)
    if ocr_total is not None:
        payload["ocr_total"] = int(ocr_total)
    try:
        cb(payload)
    except Exception:
        pass


def current_parse_cancel_event() -> threading.Event | None:
    return _PARSE_CANCEL_EVENT.get()


def is_parse_cancelled() -> bool:
    event = _PARSE_CANCEL_EVENT.get()
    return bool(event is not None and event.is_set())


@dataclass
class RawParse:
    """What a format parser returns before the shared finalization step."""

    blocks: list[Block] = field(default_factory=list)
    title: str | None = None
    warnings: list[str] = field(default_factory=list)
    source_data: dict[str, Any] | None = None
    page_count: int | None = None
    page_count_estimated: bool = False
    encoding: str | None = None
    width: int | None = None
    height: int | None = None


ParserFunc = Callable[[bytes, str | None], RawParse]


@dataclass
class ParserSpec:
    format_key: str
    extensions: list[str]
    func: ParserFunc


_PARSERS: dict[str, ParserSpec] = {}


def register_parser(format_key: str, extensions: list[str] | None = None):
    """Decorator registering a raw parser function for one canonical format."""

    def decorator(func: ParserFunc) -> ParserFunc:
        exts = extensions or PARSER_EXTENSIONS.get(format_key, [])
        _PARSERS[format_key] = ParserSpec(format_key=format_key, extensions=exts, func=func)
        return func

    return decorator


def get_parser(format_key: str) -> ParserSpec | None:
    return _PARSERS.get(format_key)


def registered_formats() -> list[str]:
    return sorted(_PARSERS)


def detect_file_parser(filename: str | None) -> str | None:
    if not filename:
        return None
    ext = PurePath(filename).suffix.lower()
    return EXTENSION_TO_PARSER.get(ext)


_WORD_RE = re.compile(r"[\w\u00C0-\uFFFF]+", re.UNICODE)


def _block_plain_text(block: Block) -> str:
    if block.type == "table" and block.rows:
        return "\n".join("\t".join(cell for cell in row) for row in block.rows)
    return block.text or ""


def document_text(blocks: list[Block], *, include_code: bool = True) -> str:
    parts: list[str] = []
    for block in blocks:
        if block.type == "code" and not include_code:
            continue
        text = _block_plain_text(block).strip()
        if text:
            parts.append(text)
    return "\n\n".join(parts)


def count_words(text: str) -> int:
    # Counts runs of letters/digits; CJK text without spaces counts each run.
    return len(_WORD_RE.findall(text or ""))


def estimate_pages(char_count: int) -> int:
    if char_count <= 0:
        return 0
    return max(1, math.ceil(char_count / 2800))


def infer_title(blocks: list[Block], filename: str | None, raw_title: str | None) -> str | None:
    if raw_title and raw_title.strip():
        return raw_title.strip()[:250]
    for block in blocks:
        if block.type == "heading" and block.text.strip():
            return block.text.strip()[:250]
    if filename:
        stem = PurePath(filename).stem.replace("_", " ").replace("-", " ").strip()
        if stem:
            return stem[:250]
    for block in blocks:
        text = _block_plain_text(block).strip()
        if text:
            return " ".join(text.split())[:80]
    return None


def ensure_block_ids(blocks: list[Block]) -> None:
    for index, block in enumerate(blocks):
        block.id = f"b{index}"


def finalize_document(
    raw: RawParse,
    *,
    format_key: str,
    filename: str | None = None,
    title: str | None = None,
    format_label: str | None = None,
    default_export: str | None = None,
) -> ParsedDocument:
    blocks = raw.blocks
    ensure_block_ids(blocks)
    plain_all = document_text(blocks, include_code=True)
    plain_translatable = document_text([b for b in blocks if b.translatable], include_code=False)
    char_count = len(plain_all)
    word_count = count_words(plain_all)
    page_count = raw.page_count
    page_estimated = raw.page_count_estimated
    if page_count is None:
        page_count = estimate_pages(char_count)
        page_estimated = True
    metadata = DocumentMetadata(
        format_label=format_label or FORMAT_LABELS.get(format_key, format_key.upper()),
        page_count=page_count,
        page_count_estimated=page_estimated,
        word_count=word_count,
        char_count=char_count,
        block_count=len(blocks),
        translatable_block_count=sum(1 for b in blocks if b.translatable),
        table_count=sum(1 for b in blocks if b.type == "table"),
        encoding=raw.encoding,
    )
    if plain_translatable.strip():
        detected_language, detected_language_confidence = detect_language_details(plain_translatable)
    else:
        detected_language, detected_language_confidence = None, None
    return ParsedDocument(
        format=format_key,
        filename=filename,
        title=infer_title(blocks, filename, title if title is not None else raw.title),
        blocks=blocks,
        metadata=metadata,
        warnings=list(dict.fromkeys(raw.warnings)),
        detected_language=detected_language,
        detected_language_confidence=detected_language_confidence,
        default_export=default_export or DEFAULT_EXPORT.get(format_key, "txt"),
        source_data=raw.source_data,
    )


def parse_bytes(
    data: bytes,
    filename: str,
    *,
    progress_cb: ParseProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> ParsedDocument:
    """Parse an uploaded file, choosing the parser from its extension."""
    if not data:
        raise ParserError("The uploaded file is empty.")
    fmt = detect_file_parser(filename)
    if not fmt:
        ext = PurePath(filename).suffix.lower() or "(no extension)"
        supported = ", ".join(sorted({e for exts in PARSER_EXTENSIONS.values() for e in exts}))
        raise UnsupportedFormatError(
            f"Unsupported file type {ext}. Supported extensions: {supported}."
        )
    return parse_with_format(
        data,
        fmt,
        filename=filename,
        progress_cb=progress_cb,
        cancel_event=cancel_event,
    )


def parse_with_format(
    data: bytes,
    format_key: str,
    *,
    filename: str | None = None,
    title: str | None = None,
    progress_cb: ParseProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> ParsedDocument:
    spec = get_parser(format_key)
    if not spec:
        raise UnsupportedFormatError(f"No parser is registered for '{format_key}'.")
    cb_token = _PARSE_PROGRESS_CB.set(progress_cb) if progress_cb is not None else None
    cancel_token = _PARSE_CANCEL_EVENT.set(cancel_event) if cancel_event is not None else None
    try:
        label = FORMAT_LABELS.get(format_key, format_key.upper())
        if format_key == "image":
            report_parse_progress(stage="ocr", percent=15, detail="Running OCR on image…")
        else:
            report_parse_progress(stage="reading", percent=5, detail=f"Reading {label} document…")
        try:
            raw = spec.func(data, filename)
        except ParserError:
            raise
        except Exception as exc:  # convert unexpected library errors into clear messages
            raise ParserError(f"Could not read the {label} file: {exc}") from exc
        if is_parse_cancelled():
            raise ParseCancelledError("Document parsing was cancelled.")
        report_parse_progress(stage="finalizing", percent=96, detail="Finalizing document structure…")
        return finalize_document(raw, format_key=format_key, filename=filename, title=title)
    finally:
        if cb_token is not None:
            _PARSE_PROGRESS_CB.reset(cb_token)
        if cancel_token is not None:
            _PARSE_CANCEL_EVENT.reset(cancel_token)


def parse_pasted_text(text: str, format_hint: str | None = None) -> ParsedDocument:
    """Parse directly pasted text. Auto-detects Markdown structure when no hint is given."""
    from app.parsers.text import looks_like_markdown

    if not text or not text.strip():
        raise ParserError("The pasted text is empty.")
    hint = (format_hint or "auto").lower()
    markdown_like = hint in {"md", "markdown"} or (hint == "auto" and looks_like_markdown(text))
    fmt = "md" if markdown_like else "txt"
    return parse_with_format(text.encode("utf-8"), fmt, filename=None, title=None)


def translator_language_label(settings: TranslationSettings, detected: str | None) -> str:
    """Human-friendly source-language label for prompts and history."""
    from app.languages import language_name

    if settings.source_language == "auto":
        if detected:
            return f"auto-detected: {language_name(detected)}"
        return "auto-detect (unknown)"
    return language_name(settings.source_language)
