"""Plain text and Markdown exporters."""

from __future__ import annotations

import re

from app.exporters.base import ExportContext, ExporterError, register_exporter
from app.exporters.helpers import (
    ListCounter,
    heading_marker,
    subtitle_time_range,
    table_rows,
    table_text,
)
from app.models import OutputBlock
from app.exporters.text_inplace import export_markdown_inplace, export_txt_inplace


def _join_blocks(items: list[tuple[str, bool]]) -> str:
    """Join rendered blocks; a tight block gets a single newline instead of a blank line."""
    output: list[str] = []
    for index, (text, tight) in enumerate(items):
        if index:
            output.append("\n" if tight else "\n\n")
        output.append(text)
    result = "".join(output).rstrip()
    return result + "\n" if result else ""


def _txt_block(block: OutputBlock, counter: ListCounter) -> tuple[str, bool] | None:
    kind = block.type
    if kind == "table":
        text = table_text(block)
        return (text, False) if text.strip() else None
    text = (block.text or "").rstrip()
    if kind == "list_item":
        if not text.strip():
            return None
        marker = counter.marker(block)
        indent = "  " * (max(1, int(block.level or 1)) - 1)
        prefix = f"{marker} "
        lines = text.split("\n")
        rendered = [f"{indent}{prefix}{lines[0]}"]
        for line in lines[1:]:
            rendered.append(f"{indent}{' ' * len(prefix)}{line}")
        return "\n".join(rendered), True
    if not text.strip():
        return None
    if kind == "heading":
        return re.sub(r"\s+", " ", text).strip(), False
    if kind == "subtitle":
        time_range = subtitle_time_range(block, sep=".")
        if time_range:
            return f"[{time_range}] {text}", False
        return text, False
    if kind == "key_value":
        if block.key_path and not block.attrs.get("definition_term"):
            return f"{block.key_path}: {text}", False
        return text, False
    return text, False


@register_exporter("txt")
def export_txt(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format in ("txt", "paste"):
        try:
            return export_txt_inplace(ctx)
        except ExporterError:
            pass
    counter = ListCounter()
    rendered_items: list[tuple[str, bool]] = []
    prev_list = False
    for block in ctx.blocks:
        if block.type != "list_item":
            counter.reset()
        rendered = _txt_block(block, counter)
        if rendered is None:
            prev_list = False
            continue
        content, _ = rendered
        is_list = block.type == "list_item"
        rendered_items.append((content, is_list and prev_list))
        prev_list = is_list
    return _join_blocks(rendered_items).encode("utf-8")


def _md_escape_table_cell(cell: str) -> str:
    return cell.replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>")


def _md_list_prefix(block: OutputBlock, marker: str) -> str:
    indent = "  " * (max(1, int(block.level or 1)) - 1)
    return f"{indent}{marker} "


def _md_block(block: OutputBlock, counter: ListCounter) -> tuple[str, bool] | None:
    kind = block.type
    if kind == "heading":
        text = re.sub(r"\s+", " ", (block.text or "").strip())
        if not text:
            return None
        return f"{heading_marker(block.level)} {text}", False
    if kind == "table":
        rows = table_rows(block)
        if not rows:
            return None
        width = len(rows[0])
        lines = []
        header = rows[0]
        lines.append("| " + " | ".join(_md_escape_table_cell(cell) for cell in header) + " |")
        lines.append("| " + " | ".join("---" for _ in range(width)) + " |")
        for row in rows[1:]:
            lines.append("| " + " | ".join(_md_escape_table_cell(cell) for cell in row) + " |")
        return "\n".join(lines), False
    text = (block.text or "").strip("\n")
    if not text.strip():
        return None
    if kind == "code":
        content = (block.text or "").rstrip("\n")
        language = ""
        raw_language = str(block.attrs.get("language") or "").strip()
        if raw_language:
            language = re.sub(r"[^A-Za-z0-9_+#.-]", "", raw_language.split()[0])[:30]
        longest = max((len(match) for match in re.findall(r"`+", content)), default=0)
        fence = "`" * max(3, longest + 1)
        return f"{fence}{language}\n{content}\n{fence}", False
    if kind == "list_item":
        marker = counter.marker(block)
        if marker == "•":
            marker = "-"
        prefix = _md_list_prefix(block, marker)
        lines = text.split("\n")
        rendered = [f"{prefix}{lines[0]}"]
        for line in lines[1:]:
            rendered.append(" " * len(prefix) + line)
        return "\n".join(rendered), True
    if kind == "quote":
        lines = [line for line in text.split("\n")]
        return "\n".join(("> " + line) if line else ">" for line in lines), False
    if kind == "subtitle":
        time_range = subtitle_time_range(block, sep=".")
        quoted = "\n".join(("> " + line) if line else ">" for line in text.split("\n"))
        if time_range:
            return f"> `{time_range}`\n>\n{quoted}", False
        return quoted, False
    if kind == "key_value":
        if block.key_path and not block.attrs.get("definition_term"):
            key = str(block.key_path).replace("`", "\\`")
            return f"`{key}`: {text}", False
        return text, False
    if kind == "caption":
        return f"*{text.replace(chr(10), ' ')}*", False
    return text, False


@register_exporter("md")
def export_markdown(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format in ("md", "markdown", "paste"):
        try:
            return export_markdown_inplace(ctx)
        except ExporterError:
            pass
    counter = ListCounter()
    items: list[tuple[str, bool]] = []
    prev_kind: str | None = None
    for block in ctx.blocks:
        if block.type != "list_item":
            counter.reset()
        rendered = _md_block(block, counter)
        if rendered is None:
            prev_kind = None
            continue
        content, _is_list = rendered
        tight = block.type == "list_item" and prev_kind == "list_item"
        items.append((content, tight))
        prev_kind = block.type
    return _join_blocks(items).encode("utf-8")
