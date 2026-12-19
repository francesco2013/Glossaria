"""SRT and WebVTT exporters that preserve cue timing."""

from __future__ import annotations

import html
import re

from app.exporters.base import ExportContext, ExporterError, register_exporter
from app.exporters.helpers import distribute_text, table_text
from app.models import OutputBlock
from app.parsers.utils import decode_bytes

_TIME_RE = re.compile(r"^(?:(\d{1,3}):)?(\d{1,2}):(\d{1,2})(?:[.,](\d{1,3}))?$")
_MARKUP_RE = re.compile(r"(<[^>]+>|\{\\[^}]*\})")


def _to_ms(value: str | None) -> int | None:
    if not value:
        return None
    match = _TIME_RE.match(str(value).strip())
    if not match:
        return None
    hours = int(match.group(1) or 0)
    minutes = int(match.group(2))
    seconds = int(match.group(3))
    millis = int((match.group(4) or "0").ljust(3, "0")[:3])
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


def _fmt_ms(value: int, *, sep: str) -> str:
    value = max(0, int(value))
    millis = value % 1000
    total_seconds = value // 1000
    seconds = total_seconds % 60
    minutes = (total_seconds // 60) % 60
    hours = total_seconds // 3600
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{sep}{millis:03d}"


def _block_cue_text(block: OutputBlock) -> str:
    if block.type == "table":
        return table_text(block)
    text = (block.text or "").strip("\n")
    if block.type == "key_value" and block.key_path and not block.attrs.get("definition_term"):
        return f"{block.key_path}: {text}"
    if block.type == "list_item":
        marker = "•" if not block.ordered else "1."
        indent = "  " * (max(1, int(block.level or 1)) - 1)
        return f"{indent}{marker} {text}"
    return text


def _build_cues(ctx: ExportContext, *, sep: str) -> list[tuple[int, int, str]]:
    """Build a monotonic cue list without losing any translated block.

    Properly timed subtitle blocks keep their original timestamps. Everything
    else (paragraphs, tables, an untimed cue, …) is converted into generated
    cues that are placed after the last original cue, so mixed documents keep
    all of their content without creating overlaps.
    """
    timed_cues: list[tuple[int, int, str]] = []
    convertible: list[OutputBlock] = []
    for block in ctx.blocks:
        if block.type == "subtitle":
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            start = _to_ms(block.start)
            end = _to_ms(block.end)
            if start is not None and end is not None and end > start:
                timed_cues.append((start, end, text))
                continue
            convertible.append(block)
        else:
            convertible.append(block)
    cues: list[tuple[int, int, str]] = list(timed_cues)
    cursor_end = max((cue[1] for cue in timed_cues), default=0)
    for block in convertible:
        if block.type == "subtitle":
            text = (block.text or "").strip("\n")
        else:
            text = _block_cue_text(block)
        if not text.strip():
            continue
        start_ms = 0 if not cues else cursor_end + 250
        word_count = len(re.findall(r"\S+", text))
        duration = max(2000, min(10000, int((0.6 + word_count / 2.6) * 1000)))
        end_ms = start_ms + duration
        cues.append((start_ms, end_ms, text))
        cursor_end = end_ms
    return cues


def _render(ctx: ExportContext, *, vtt: bool) -> bytes:
    sep = "." if vtt else ","
    cues = _build_cues(ctx, sep=sep)
    if not cues:
        raise ExporterError("There is no translated content to export as subtitles.")
    if vtt:
        blocks = ["WEBVTT"]
        for index, (start, end, text) in enumerate(cues, start=1):
            blocks.append(f"{index}\n{_fmt_ms(start, sep=sep)} --> {_fmt_ms(end, sep=sep)}\n{text}")
        return ("\n\n".join(blocks) + "\n").encode("utf-8")
    blocks = []
    for index, (start, end, text) in enumerate(cues, start=1):
        blocks.append(f"{index}\n{_fmt_ms(start, sep=sep)} --> {_fmt_ms(end, sep=sep)}\n{text}")
    return ("\n\n".join(blocks) + "\n").encode("utf-8")


def _decode_subtitle_source(ctx: ExportContext) -> tuple[str, str, str]:
    if ctx.source_bytes is None:
        raise ExporterError("The original subtitle source is not available.")
    text, encoding = decode_bytes(
        ctx.source_bytes,
        preferred=ctx.document.metadata.encoding,
    )
    newline = "\r\n" if "\r\n" in text else "\n"
    return text, encoding, newline


def _encode_subtitle_text(text: str, encoding: str, newline: str) -> bytes:
    rendered = text.replace("\n", newline)
    try:
        return rendered.encode(encoding or "utf-8")
    except Exception:
        return rendered.encode("utf-8")


def _replace_subtitle_body(
    chunk: str,
    translated: str,
) -> str:
    lines = chunk.split("\n")
    timing_pos = next((index for index, line in enumerate(lines) if "-->" in line), None)
    if timing_pos is None:
        return chunk
    raw_body = "\n".join(lines[timing_pos + 1 :])
    tokens = _MARKUP_RE.split(raw_body)
    text_indexes = [
        index
        for index, token in enumerate(tokens)
        if token and not _MARKUP_RE.fullmatch(token)
    ]
    if not text_indexes:
        return chunk
    chunks = distribute_text([tokens[index] for index in text_indexes], html.escape(translated or "", quote=False))
    for index, chunk_text in zip(text_indexes, chunks):
        tokens[index] = chunk_text
    body = "".join(tokens)
    return "\n".join(lines[: timing_pos + 1] + body.split("\n"))


def export_srt_inplace(ctx: ExportContext) -> bytes:
    text, encoding, newline = _decode_subtitle_source(ctx)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    chunks = re.split(r"\n[ \t]*\n+", normalized)
    translated_cues = {
        block.attrs.get("cue_index"): block.text or ""
        for block in ctx.blocks
        if block.status == "done" and block.type == "subtitle"
    }
    if not translated_cues:
        return ctx.source_bytes or b""
    cue_index = 0
    output: list[str] = []
    for chunk in chunks:
        lines = chunk.split("\n")
        if not any(line.strip() for line in lines):
            continue
        timing_pos = next((index for index, line in enumerate(lines) if "-->" in line), None)
        if timing_pos is None:
            output.append(chunk)
            continue
        body = [line for line in lines[timing_pos + 1 :] if line.strip()]
        if body:
            if cue_index in translated_cues:
                output.append(_replace_subtitle_body(chunk, translated_cues[cue_index]))
            else:
                output.append(chunk)
            cue_index += 1
        else:
            output.append(chunk)
    rendered = "\n\n".join(output) + "\n"
    return _encode_subtitle_text(rendered, encoding, newline)


def export_vtt_inplace(ctx: ExportContext) -> bytes:
    text, encoding, newline = _decode_subtitle_source(ctx)
    normalized = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff").strip()
    raw_blocks = re.split(r"\n[ \t]*\n+", normalized)
    if not raw_blocks or not raw_blocks[0].lstrip().startswith("WEBVTT"):
        raise ExporterError("The original WebVTT file is no longer readable.")
    translated_cues = {
        block.attrs.get("cue_index"): block.text or ""
        for block in ctx.blocks
        if block.status == "done" and block.type == "subtitle"
    }
    if not translated_cues:
        return ctx.source_bytes or b""
    output = [raw_blocks[0]]
    cue_index = 0
    for raw_chunk in raw_blocks[1:]:
        chunk = raw_chunk.strip("\n")
        if not chunk.strip():
            continue
        chunk_lines = chunk.split("\n")
        first = chunk_lines[0].strip()
        if first.startswith(("NOTE", "STYLE", "REGION")):
            output.append(chunk)
            continue
        timing_pos = next((index for index, line in enumerate(chunk_lines[:3]) if "-->" in line), None)
        if timing_pos is None:
            output.append(chunk)
            continue
        body = [line for line in chunk_lines[timing_pos + 1 :] if line.strip()]
        if body:
            if cue_index in translated_cues:
                output.append(_replace_subtitle_body(chunk, translated_cues[cue_index]))
            else:
                output.append(chunk)
            cue_index += 1
        else:
            output.append(chunk)
    rendered = "\n\n".join(output) + "\n"
    return _encode_subtitle_text(rendered, encoding, newline)


@register_exporter("srt")
def export_srt(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format == "srt":
        try:
            return export_srt_inplace(ctx)
        except ExporterError:
            pass
    return _render(ctx, vtt=False)


@register_exporter("vtt")
def export_vtt(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format == "vtt":
        try:
            return export_vtt_inplace(ctx)
        except ExporterError:
            pass
    return _render(ctx, vtt=True)
