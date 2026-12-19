"""In-place TXT and Markdown exporters."""

from __future__ import annotations

import re

from app.exporters.base import ExportContext, ExporterError
from app.exporters.helpers import distribute_text
from app.parsers.utils import clean_text, decode_bytes
from app.models import OutputBlock

_LIST_PREFIX_RE = re.compile(r"^([ \t]*(?:[-+*]|\d{1,9}[.)])[ \t]+)")
_ATX_HEADING_RE = re.compile(r"^([ \t]{0,3}#{1,6}[ \t]+)(.*?)([ \t]+#+[ \t]*)?$")
_SETEXT_RE = re.compile(r"^[ \t]*(=+|-+)[ \t]*$")
_QUOTE_PREFIX_RE = re.compile(r"^([ \t]*>[ \t]?)")
_TABLE_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*$")


def _decode_source(ctx: ExportContext) -> tuple[str, str, str, str, str]:
    if ctx.source_bytes is None:
        raise ExporterError("The original source file is not available for in-place export.")
    decoded, encoding = decode_bytes(
        ctx.source_bytes,
        preferred=ctx.document.metadata.encoding,
    )
    newline = "\r\n" if "\r\n" in decoded else "\n"
    normalized = decoded.replace("\r\n", "\n").replace("\r", "\n")
    leading = normalized[: len(normalized) - len(normalized.lstrip("\n"))]
    trailing = normalized[len(normalized.rstrip("\n")) :]
    return clean_text(decoded), encoding, newline, leading, trailing


def _encode_source(text: str, encoding: str, newline: str) -> bytes:
    rendered = text.replace("\n", newline)
    try:
        return rendered.encode(encoding or "utf-8")
    except Exception:
        return rendered.encode("utf-8")


def _leading_indent(line: str) -> str:
    return re.match(r"^[ \t]*", line).group(0) if line else ""


def _apply_replacements(
    lines: list[str],
    replacements: list[tuple[int, int, list[str]]],
) -> list[str]:
    output: list[str] = []
    cursor = 0
    for start, end, new_lines in sorted(replacements, key=lambda item: item[0]):
        if start < cursor or start >= len(lines) or end < start:
            continue
        output.extend(lines[cursor:start])
        output.extend(new_lines)
        cursor = min(len(lines), end + 1)
    output.extend(lines[cursor:])
    return output


def _line_span(block: OutputBlock) -> tuple[int, int] | None:
    start = block.attrs.get("line_start")
    end = block.attrs.get("line_end")
    if not isinstance(start, int) or not isinstance(end, int):
        return None
    return start, max(start, end)


def _replace_text_lines(
    lines: list[str],
    span: tuple[int, int],
    translated: str,
    *,
    is_list: bool,
    list_prefix: str | None = None,
) -> list[str]:
    start, end = span
    original = lines[start : end + 1]
    if not original:
        return []
    normalized = (translated or "").replace("\r", " ").replace("\n", " ")
    if is_list:
        first = original[0]
        prefix = list_prefix
        if not prefix:
            match = _LIST_PREFIX_RE.match(first)
            prefix = match.group(1) if match else _leading_indent(first)
        continuation = " " * len(prefix)
        if len(original) == 1:
            return [prefix + " ".join(normalized.split())]
        chunks = distribute_text([line.strip() for line in original], normalized)
        return [
            (prefix if index == 0 else continuation) + chunk.strip()
            for index, chunk in enumerate(chunks)
        ]
    prefixes = [_leading_indent(line) for line in original]
    if len(original) == 1:
        return [prefixes[0] + " ".join(normalized.split())]
    chunks = distribute_text([line.strip() for line in original], normalized)
    return [prefixes[index] + chunk.strip() for index, chunk in enumerate(chunks)]


def export_txt_inplace(ctx: ExportContext) -> bytes:
    text, encoding, newline, leading, trailing = _decode_source(ctx)
    lines = text.split("\n")
    replacements: list[tuple[int, int, list[str]]] = []
    for block in ctx.blocks:
        if block.status != "done" or block.type == "code":
            continue
        span = _line_span(block)
        if span is None:
            if block.translatable:
                raise ExporterError(
                    "The original text cannot be mapped back to its source lines for this export."
                )
            continue
        replacements.append(
            (
                span[0],
                span[1],
                _replace_text_lines(
                    lines,
                    span,
                    block.text or "",
                    is_list=block.type == "list_item",
                    list_prefix=block.attrs.get("list_prefix"),
                ),
            )
        )
    if not replacements:
        return ctx.source_bytes or b""
    rendered = leading + "\n".join(_apply_replacements(lines, replacements)) + trailing
    return _encode_source(rendered, encoding, newline)


def _md_escape_cell(value: str) -> str:
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")


def _format_md_table_row(template: str, cells: list[str]) -> str:
    stripped = template.strip()
    leading = "| " if stripped.startswith("|") else ""
    trailing = " |" if stripped.endswith("|") else ""
    prefix = _leading_indent(template)
    return prefix + leading + " | ".join(_md_escape_cell(cell) for cell in cells) + trailing


def _markdown_replacement(
    block: OutputBlock,
    lines: list[str],
    span: tuple[int, int],
) -> list[str] | None:
    start, end = span
    original = lines[start : end + 1]
    if not original:
        return None
    translated = (block.text or "").strip("\n")
    if block.type == "table":
        rows = block.rows or []
        separator_index = next(
            (index for index, line in enumerate(original) if _TABLE_SEPARATOR_RE.match(line)),
            None,
        )
        target_indexes = [
            index for index in range(len(original)) if separator_index is None or index != separator_index
        ]
        if len(target_indexes) != len(rows):
            return None
        new_lines = list(original)
        for row_index, row in enumerate(rows):
            line_index = target_indexes[row_index]
            new_lines[line_index] = _format_md_table_row(original[line_index], [str(cell) for cell in row])
        return new_lines
    if block.type == "heading":
        if len(original) >= 2 and _SETEXT_RE.match(original[1]):
            return [original[0][: len(_leading_indent(original[0]))] + " ".join(translated.split())] + original[1:]
        match = _ATX_HEADING_RE.match(original[0])
        if match:
            closing = match.group(3) or ""
            return [match.group(1) + " ".join(translated.split()) + closing]
        return _replace_text_lines(lines, span, translated, is_list=False)
    if block.type == "list_item":
        match = _LIST_PREFIX_RE.match(original[0])
        prefix = match.group(1) if match else _leading_indent(original[0])
        return _replace_text_lines(lines, span, translated, is_list=True, list_prefix=prefix)
    if block.type == "quote":
        prefixes = []
        for line in original:
            match = _QUOTE_PREFIX_RE.match(line)
            prefixes.append(match.group(1) if match else _leading_indent(line))
        normalized = " ".join(translated.split())
        if len(original) == 1:
            return [(prefixes[0] if prefixes else "> ") + normalized]
        chunks = distribute_text([line.strip() for line in original], normalized)
        return [prefixes[index] + chunk.strip() for index, chunk in enumerate(chunks)]
    if block.type in ("code", "html_block"):
        return None
    return _replace_text_lines(lines, span, translated, is_list=False)


def export_markdown_inplace(ctx: ExportContext) -> bytes:
    text, encoding, newline, leading, trailing = _decode_source(ctx)
    lines = text.split("\n")
    replacements: list[tuple[int, int, list[str]]] = []
    for block in ctx.blocks:
        if block.status != "done":
            continue
        span = _line_span(block)
        if span is None:
            if block.translatable:
                raise ExporterError(
                    "The original Markdown cannot be mapped back to its source lines for this export."
                )
            continue
        new_lines = _markdown_replacement(block, lines, span)
        if new_lines is not None:
            replacements.append((span[0], span[1], new_lines))
    if not replacements:
        return ctx.source_bytes or b""
    rendered = leading + "\n".join(_apply_replacements(lines, replacements)) + trailing
    return _encode_source(rendered, encoding, newline)
