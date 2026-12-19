"""In-place Excel workbook exporter."""

from __future__ import annotations

import io

from app.exporters.base import ExportContext, ExporterError


def export_xlsx_inplace(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is None:
        raise ExporterError("The original Excel source is not available.")
    if ctx.document.format != "xlsx":
        raise ExporterError("The original source is not an Excel workbook.")
    try:
        from openpyxl import load_workbook
        from openpyxl.cell.cell import MergedCell
    except Exception as exc:  # pragma: no cover
        raise ExporterError("Excel export requires openpyxl.") from exc
    done_blocks = [
        block
        for block in ctx.blocks
        if block.status == "done" and block.translatable
    ]
    if not done_blocks:
        return ctx.source_bytes
    for block in done_blocks:
        row_numbers = block.attrs.get("row_numbers")
        if (
            not isinstance(block.attrs.get("sheet_index"), int)
            or not isinstance(row_numbers, list)
            or len(row_numbers) != len(block.rows or [])
        ):
            raise ExporterError("This workbook does not contain source locations for all translated cells.")
    filename = (ctx.document.filename or "").lower()
    try:
        workbook = load_workbook(
            io.BytesIO(ctx.source_bytes),
            data_only=False,
            keep_vba=filename.endswith(".xlsm"),
        )
    except Exception as exc:
        raise ExporterError(f"Could not reopen the original workbook: {exc}") from exc
    try:
        sheets = list(workbook.worksheets)
        for block in done_blocks:
            sheet_index = int(block.attrs.get("sheet_index", -1))
            if not (0 <= sheet_index < len(sheets)):
                continue
            worksheet = sheets[sheet_index]
            row_numbers = block.attrs.get("row_numbers") or []
            for row_number, values in zip(row_numbers, block.rows or []):
                if not isinstance(row_number, int) or row_number < 1:
                    continue
                for column_index, value in enumerate(values, start=1):
                    try:
                        cell = worksheet.cell(row=row_number, column=column_index)
                    except Exception:
                        continue
                    if isinstance(cell, MergedCell) or cell.data_type == "f":
                        continue
                    cell.value = str(value)
        output = io.BytesIO()
        workbook.save(output)
        return output.getvalue()
    except ExporterError:
        raise
    except Exception as exc:
        raise ExporterError(f"Could not rebuild the original workbook: {exc}") from exc
    finally:
        try:
            workbook.close()
        except Exception:
            pass
