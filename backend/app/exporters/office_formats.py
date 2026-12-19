"""Excel (.xlsx) and CSV exporters."""

from __future__ import annotations

import csv
import io
import re
from pathlib import PurePath

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.exporters.base import ExportContext, ExporterError, register_exporter
from app.exporters.helpers import ListCounter, subtitle_time_range, table_rows
from app.exporters.xlsx_inplace import export_xlsx_inplace

_HEADER_FILL = PatternFill("solid", fgColor="EFE7D7")
_HEADER_FONT = Font(bold=True, color="2B251E")
_BODY_ALIGNMENT = Alignment(vertical="top", wrap_text=True)
_MAX_CELL_CHARS = 32767
_INVALID_SHEET_CHARS = re.compile(r"[\[\]:*?/\\]")
_HEADING_FONT = Font(bold=True, size=12, color="2B251E")
_CODE_FONT = Font(name="Consolas", size=10, color="33302B")
_KEY_FONT = Font(name="Consolas", size=9, bold=True, color="8A6727")


def _has_content(block) -> bool:
    if block.type == "table":
        rows = table_rows(block)
        return bool(rows) and any(cell.strip() for row in rows for cell in row)
    return bool((block.text or "").strip())


def _safe_cell(value: str, *, where: str) -> str:
    text = str(value)
    if len(text) > _MAX_CELL_CHARS:
        raise ExporterError(
            f"A cell in {where} is longer than Excel's {_MAX_CELL_CHARS:,}-character limit. "
            "Export as .txt, .md, or .docx to keep it intact."
        )
    return text


def _clean_sheet_title(name: str, fallback: str, used: set[str]) -> str:
    base = _INVALID_SHEET_CHARS.sub(" ", name or "").strip().strip("'")
    base = re.sub(r"\s+", " ", base)[:31] or fallback
    candidate = base
    counter = 2
    while candidate.lower() in used:
        suffix = f" ({counter})"
        candidate = base[: 31 - len(suffix)] + suffix
        counter += 1
    used.add(candidate.lower())
    return candidate


def _write_sheet(ws, rows: list[list[str]], *, header_rows: int, where: str) -> None:
    for row in rows:
        ws.append([_safe_cell(cell, where=where) for cell in row])
    header_rows = max(0, min(len(rows), header_rows))
    width = max((len(row) for row in rows), default=0)
    for row_index in range(1, len(rows) + 1):
        for column_index in range(1, width + 1):
            cell = ws.cell(row=row_index, column=column_index)
            cell.alignment = _BODY_ALIGNMENT
            if row_index <= header_rows:
                cell.font = _HEADER_FONT
                cell.fill = _HEADER_FILL
    for column_index in range(1, width + 1):
        longest = 8
        for row in rows[:200]:
            if column_index - 1 < len(row):
                first_line = str(row[column_index - 1]).split("\n")[0]
                longest = max(longest, len(first_line) + 2)
        ws.column_dimensions[get_column_letter(column_index)].width = min(55, max(10, longest))
    if header_rows > 0:
        try:
            ws.freeze_panes = f"A{header_rows + 1}"
        except Exception:
            pass


def _table_sheet_title(block, index: int) -> str:
    attrs = block.attrs or {}
    if attrs.get("source") == "csv" and attrs.get("filename"):
        stem = PurePath(str(attrs["filename"])).stem
        if stem:
            return stem
    return str(attrs.get("sheet_name") or f"Table {index + 1}")


def _header_count(block, row_count: int) -> int:
    try:
        return max(0, min(row_count, int(block.attrs.get("header_rows") or 0)))
    except (TypeError, ValueError):
        return 0


def _document_flow(ctx: ExportContext) -> list[tuple[list[str], str]]:
    """Flatten a mixed document into (row, style) pairs for the 'Document' sheet."""
    items: list[tuple[list[str], str]] = []
    counter = ListCounter()
    previous_type: str | None = None
    for block in ctx.blocks:
        if block.type != "list_item":
            counter.reset()
        if not _has_content(block):
            previous_type = None
            continue
        if block.type == "table":
            if items and previous_type is not None and items[-1][0]:
                items.append(([], "blank"))
            rows = table_rows(block)
            header_rows = _header_count(block, len(rows))
            for index, row in enumerate(rows):
                items.append((row, "table_header" if index < header_rows else "normal"))
            items.append(([], "blank"))
            previous_type = "table"
            continue
        if previous_type == "table" and items and items[-1][0]:
            items.append(([], "blank"))
        text = (block.text or "").strip("\n")
        if block.type == "heading":
            items.append(([re.sub(r"\s+", " ", text).strip()], "heading"))
        elif block.type == "list_item":
            marker = counter.marker(block)
            indent = "  " * (max(1, int(block.level or 1)) - 1)
            items.append(([f"{indent}{marker}", text], "list"))
        elif block.type == "subtitle":
            time_range = subtitle_time_range(block, sep=".")
            items.append(([f"[{time_range}] {text}" if time_range else text], "normal"))
        elif block.type == "key_value":
            if block.key_path and not block.attrs.get("definition_term"):
                items.append(([str(block.key_path), text], "kv"))
            else:
                items.append(([text], "normal"))
        elif block.type == "code":
            items.append(([text], "code"))
        else:
            items.append(([text], "normal"))
        previous_type = block.type
    while items and not items[-1][0]:
        items.pop()
    return items


@register_exporter("xlsx")
def export_xlsx(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format == "xlsx":
        try:
            return export_xlsx_inplace(ctx)
        except ExporterError:
            pass
    content_blocks = [block for block in ctx.blocks if _has_content(block)]
    if not content_blocks:
        raise ExporterError("There is no translated content to export as an Excel workbook.")
    workbook = Workbook()
    default_sheet = workbook.active
    workbook.remove(default_sheet)
    tables_only = all(block.type == "table" for block in content_blocks)
    used_titles: set[str] = set()
    try:
        if tables_only:
            for index, block in enumerate(content_blocks):
                rows = table_rows(block)
                title = _clean_sheet_title(
                    _table_sheet_title(block, index), f"Table {index + 1}", used_titles
                )
                ws = workbook.create_sheet(title)
                _write_sheet(ws, rows, header_rows=_header_count(block, len(rows)), where=f"sheet '{title}'")
        else:
            title = _clean_sheet_title("Document", "Document", used_titles)
            ws = workbook.create_sheet(title)
            flow = _document_flow(ctx)
            max_columns = 1
            for row, style in flow:
                if not row:
                    # A spacer row between blocks/tables.
                    ws.append([])
                    continue
                ws.append([_safe_cell(cell, where="the Document sheet") for cell in row])
                row_index = ws.max_row
                max_columns = max(max_columns, len(row))
                for column_index in range(1, len(row) + 1):
                    cell = ws.cell(row=row_index, column=column_index)
                    cell.alignment = _BODY_ALIGNMENT
                    if style == "heading":
                        cell.font = _HEADING_FONT
                    elif style == "table_header":
                        cell.font = _HEADER_FONT
                        cell.fill = _HEADER_FILL
                    elif style == "code":
                        cell.font = _CODE_FONT
                    elif style == "kv" and column_index == 1:
                        cell.font = _KEY_FONT
            ws.column_dimensions["A"].width = 48
            if max_columns >= 2:
                ws.column_dimensions["B"].width = 92
            for column_index in range(3, max_columns + 1):
                ws.column_dimensions[get_column_letter(column_index)].width = 24
        output = io.BytesIO()
        workbook.save(output)
    except ExporterError:
        raise
    except Exception as exc:
        raise ExporterError(f"Could not create the Excel workbook: {exc}") from exc
    return output.getvalue()


def _csv_rows(ctx: ExportContext) -> list[list[str]]:
    content_blocks = [block for block in ctx.blocks if _has_content(block)]
    if len(content_blocks) == 1 and content_blocks[0].type == "table":
        return table_rows(content_blocks[0])
    return [row for row, _style in _document_flow(ctx)]


@register_exporter("csv")
def export_csv(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format == "csv":
        tables = [block for block in ctx.blocks if block.type == "table"]
        if not tables:
            return ctx.source_bytes
        table = tables[0]
        if table.status != "done":
            return ctx.source_bytes
        delimiter = str(table.attrs.get("delimiter") or ",")
        quotechar = str(table.attrs.get("quotechar") or '"')
        line_terminator = str(table.attrs.get("lineterminator") or "\n")
        buffer = io.StringIO()
        writer = csv.writer(
            buffer,
            delimiter=delimiter,
            quotechar=quotechar,
            quoting=csv.QUOTE_MINIMAL,
            lineterminator=line_terminator,
        )
        for row in table.rows or []:
            writer.writerow([str(cell) for cell in row])
        rendered = buffer.getvalue()
        try:
            return rendered.encode(ctx.document.metadata.encoding or "utf-8")
        except Exception:
            return rendered.encode("utf-8")
    rows = _csv_rows(ctx)
    if not rows:
        raise ExporterError("There is no translated content to export as CSV.")
    buffer = io.StringIO()
    writer = csv.writer(
        buffer, delimiter=",", quotechar='"', quoting=csv.QUOTE_MINIMAL, lineterminator="\n"
    )
    for row in rows:
        writer.writerow(row)
    return buffer.getvalue().encode("utf-8")
