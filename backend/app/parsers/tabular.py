"""CSV/TSV and Excel workbook parsers."""

from __future__ import annotations

import csv
import datetime as _dt
import io
import itertools
import re
from typing import Any

from app.models import Block
from app.parsers.base import ParserError, RawParse, register_parser
from app.parsers.utils import clean_text, decode_bytes

_NUMERIC_RE = re.compile(r"^[+-]?(?:\d+(?:[.,]\d+)?|[$€£¥]\s*\d[\d.,]*|\d+(?:\.\d+)?%)$")


def _guess_header(rows: list[list[str]]) -> int:
    """Conservative header-row heuristic for spreadsheets and CSVs."""
    if len(rows) < 2:
        return 0
    first = [cell.strip() for cell in rows[0]]
    if not first or any(not cell for cell in first):
        return 0
    if len(set(first)) != len(first):
        return 0
    if any(_NUMERIC_RE.match(cell) for cell in first):
        return 0
    if any(len(cell) > 80 for cell in first):
        return 0
    # Header rows seldom have sentence punctuation at the end.
    if any(cell.endswith((".", "!", "?")) and len(cell.split()) > 4 for cell in first):
        return 0
    return 1


def _pad_rows(rows: list[list[str]]) -> list[list[str]]:
    width = max((len(row) for row in rows), default=0)
    return [row + [""] * (width - len(row)) for row in rows]


def _trim_empty_edges(rows: list[list[str]]) -> list[list[str]]:
    while rows and not any(cell.strip() for cell in rows[0]):
        rows.pop(0)
    while rows and not any(cell.strip() for cell in rows[-1]):
        rows.pop()
    if not rows:
        return []
    width = max((len(row) for row in rows), default=0)
    # Trim columns that are empty in every row (from the right only, preserving layout).
    while width > 0 and all(not (row[width - 1].strip() if width - 1 < len(row) else "") for row in rows):
        width -= 1
    trimmed: list[list[str]] = []
    for row in rows:
        values = list(row[:width]) + [""] * max(0, width - len(row))
        trimmed.append(values)
    return trimmed


def _csv_delimiter(text: str, suffix: str) -> str:
    if suffix.lower() in (".tsv", ".tab"):
        return "\t"
    sample_lines = [line for line in text.splitlines() if line.strip()][:30]
    sample = "\n".join(sample_lines)
    if sample:
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            return dialect.delimiter
        except csv.Error:
            pass
    counts = {delimiter: sample.count(delimiter) for delimiter in (",", ";", "\t", "|")}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


@register_parser("csv")
def parse_csv(data: bytes, filename: str | None) -> RawParse:
    text, encoding = decode_bytes(data)
    suffix = ""
    if filename and "." in filename:
        suffix = "." + filename.rsplit(".", 1)[-1].lower()
    delimiter = _csv_delimiter(text, suffix)
    line_terminator = "\r\n" if "\r\n" in text else "\n"
    quote_char = '"'
    sample = "\n".join(line for line in text.splitlines() if line.strip())[:4000]
    if sample:
        try:
            quote_char = csv.Sniffer().sniff(sample, delimiters=delimiter).quotechar or '"'
        except csv.Error:
            quote_char = '"'
    rows: list[list[str]] = []
    truncated = False
    try:
        reader = csv.reader(io.StringIO(text), delimiter=delimiter)
        for index, row in enumerate(reader):
            if index >= 100_000:
                truncated = True
                break
            cleaned = [clean_text(cell) for cell in row]
            if any(cell.strip() for cell in cleaned):
                rows.append(cleaned)
    except csv.Error as exc:
        raise ParserError(f"Could not parse the CSV file: {exc}") from exc
    rows = _trim_empty_edges(rows)
    if not rows:
        raise ParserError("The CSV file contains no data rows.")
    rows = _pad_rows(rows)
    header_rows = _guess_header(rows)
    warnings: list[str] = []
    if truncated:
        warnings.append("The CSV file exceeded 100,000 rows; only the first 100,000 rows were parsed.")
    block = Block(
        id="",
        type="table",
        rows=rows,
        translatable=True,
        attrs={
            "delimiter": delimiter,
            "header_rows": header_rows,
            "source": "csv",
            "filename": filename or "",
            "lineterminator": line_terminator,
            "quotechar": quote_char,
        },
    )
    return RawParse(blocks=[block], warnings=warnings, encoding=encoding)


def _excel_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        if value != value:  # NaN
            return ""
        if value.is_integer():
            return str(int(value))
        return format(value, ".15g")
    if isinstance(value, _dt.datetime):
        if value.time() == _dt.time(0, 0):
            return value.date().isoformat()
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, (_dt.date, _dt.time)):
        return value.isoformat()
    return str(value)


@register_parser("xlsx")
def parse_xlsx(data: bytes, filename: str | None) -> RawParse:
    try:
        from openpyxl import load_workbook
    except Exception as exc:  # pragma: no cover
        raise ParserError("Excel parsing requires the openpyxl package.") from exc

    max_rows = 20_000
    try:
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ParserError(
            "Could not read the Excel workbook. It may be corrupt or in an unsupported format. "
            f"Details: {exc}"
        ) from exc
    blocks: list[Block] = []
    warnings: list[str] = []
    formula_workbook = None
    title = None
    try:
        try:
            formula_workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=False)
        except Exception:
            formula_workbook = None
        try:
            title = (workbook.properties.title or "").strip() or None
        except Exception:
            title = None
        for sheet_index, sheet in enumerate(workbook.worksheets):
            formula_sheet = None
            if formula_workbook is not None and sheet_index < len(formula_workbook.worksheets):
                formula_sheet = formula_workbook.worksheets[sheet_index]
            rows: list[list[str]] = []
            row_numbers: list[int] = []
            missing_cached = 0
            truncated = False
            row_count = 0
            sheet_title = sheet.title or f"Sheet{sheet_index + 1}"
            try:
                value_iter = sheet.iter_rows(values_only=True)
                formula_iter = (
                    formula_sheet.iter_rows(values_only=True) if formula_sheet is not None else itertools.repeat(())
                )
                for value_row, formula_row in itertools.zip_longest(value_iter, formula_iter, fillvalue=()):
                    if row_count >= max_rows:
                        if any(cell is not None and str(cell).strip() for cell in value_row if cell is not None) or any(
                            cell is not None and str(cell).strip() for cell in formula_row if cell is not None
                        ):
                            truncated = True
                        break
                    row_count += 1
                    width = max(len(value_row), len(formula_row))
                    cells: list[str] = []
                    for column in range(width):
                        value = value_row[column] if column < len(value_row) else None
                        formula = formula_row[column] if column < len(formula_row) else None
                        if value is None or (isinstance(value, str) and not value.strip()):
                            if isinstance(formula, str) and formula.startswith("="):
                                cells.append(formula)
                                missing_cached += 1
                            else:
                                cells.append(_excel_value(value))
                        else:
                            cells.append(_excel_value(value))
                    while cells and not cells[-1].strip():
                        cells.pop()
                    if any(cell.strip() for cell in cells):
                        rows.append(cells)
                        row_numbers.append(row_count)
            except Exception as exc:
                warnings.append(f"Sheet '{sheet_title}' could not be fully read: {exc}")
            rows = _trim_empty_edges(rows)
            if not rows:
                continue
            rows = _pad_rows(rows)
            if truncated:
                warnings.append(
                    f"Sheet '{sheet_title}' exceeded {max_rows:,} rows; only the first {max_rows:,} rows were parsed."
                )
            if missing_cached:
                warnings.append(
                    f"{missing_cached} formula cell(s) in sheet '{sheet_title}' had no cached result; "
                    "the formula text was kept instead. Recalculate and save the workbook for cleaner results."
                )
            blocks.append(
                Block(
                    id="",
                    type="table",
                    rows=rows,
                    translatable=True,
                    attrs={
                        "sheet_name": sheet_title,
                        "sheet_index": sheet_index,
                        "header_rows": _guess_header(rows),
                        "source": "xlsx",
                        "row_numbers": row_numbers,
                    },
                )
            )
    finally:
        try:
            workbook.close()
        except Exception:
            pass
        if formula_workbook is not None:
            try:
                formula_workbook.close()
            except Exception:
                pass
    if not blocks:
        warnings.append("No cell data was found in the workbook.")
    return RawParse(blocks=blocks, title=title, warnings=warnings, source_data={"sheet_count": len(workbook.worksheets)})
