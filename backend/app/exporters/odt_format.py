"""In-place ODT exporter preserving the original OpenDocument package."""

from __future__ import annotations

import io

from lxml import etree

from app.exporters.archive import open_archive, rebuild_archive
from app.exporters.base import ExportContext, ExporterError, register_exporter
from app.exporters.helpers import distribute_text

_TEXT_NS = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_TABLE_NS = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _resolve(root: object, path: list[int]) -> object | None:
    current = root
    for index in path:
        try:
            current = current[index]
        except (IndexError, TypeError):
            return None
    return current


def _text_slots(element: object, *, skip_table: bool = False) -> list[tuple[object, str]]:
    slots: list[tuple[object, str]] = []

    def visit(node: object) -> None:
        if getattr(node, "text", None) is not None:
            slots.append((node, "text"))
        for child in node:
            if _local(child.tag) in (
                "note",
                "annotation",
                "bookmark",
                "bookmark-start",
                "bookmark-end",
                "reference-mark",
            ):
                continue
            if skip_table and _local(child.tag) == "table":
                continue
            visit(child)
            if getattr(child, "tail", None) is not None:
                slots.append((child, "tail"))

    visit(element)
    return slots


def _replace_text(element: object, translated: str, *, skip_table: bool = False) -> None:
    slots = _text_slots(element, skip_table=skip_table)
    if not slots:
        return
    segments = [getattr(node, attr) or "" for node, attr in slots]
    chunks = distribute_text(segments, translated or "")
    for (node, attr), chunk in zip(slots, chunks):
        setattr(node, attr, chunk)


def _row_cells(table: object) -> list[list[object]]:
    rows: list[list[object]] = []

    def collect(container: object) -> None:
        for child in container:
            name = _local(child.tag)
            if name == "table-header-rows":
                collect(child)
            elif name in ("table-rows", "table-row-group"):
                collect(child)
            elif name == "table-row":
                cells: list[object] = []
                for cell in child:
                    if _local(cell.tag) not in ("table-cell", "covered-table-cell"):
                        continue
                    if _local(cell.tag) != "table-cell":
                        continue
                    try:
                        repeat = int(cell.get(f"{{{_TABLE_NS}}}number-columns-repeated") or "1")
                    except ValueError:
                        repeat = 1
                    repeat = max(1, min(repeat, 64))
                    cells.extend([cell] * repeat)
                while cells and not "".join(cells[-1].itertext()).strip():
                    cells.pop()
                if not cells:
                    continue
                try:
                    row_repeat = int(child.get(f"{{{_TABLE_NS}}}number-rows-repeated") or "1")
                except ValueError:
                    row_repeat = 1
                row_repeat = max(1, min(row_repeat, 64))
                for _ in range(row_repeat):
                    rows.append(list(cells))

    collect(table)
    return rows


def _replace_table(table: object, rows: list[list[str]]) -> None:
    cell_rows = _row_cells(table)
    for cells, values in zip(cell_rows, rows):
        for cell, value in zip(cells, values):
            _replace_text(cell, str(value), skip_table=True)


def _fallback_odt(ctx: ExportContext) -> bytes:
    try:
        from odf.opendocument import OpenDocumentText
        from odf.table import Table, TableCell, TableRow
        from odf.text import H, P
    except Exception as exc:  # pragma: no cover
        raise ExporterError("ODT export requires odfpy.") from exc
    document = OpenDocumentText()
    for block in ctx.blocks:
        if block.status not in ("done", "kept"):
            continue
        if block.type == "heading":
            document.text.addElement(H(outlinelevel=max(1, min(9, int(block.level or 1))), text=block.text or ""))
            continue
        if block.type == "table":
            table = Table(name=f"Table {len(document.text.childNodes) + 1}")
            for row in block.rows or []:
                table_row = TableRow()
                for value in row:
                    cell = TableCell()
                    cell.addElement(P(text=str(value)))
                    table_row.addElement(cell)
                table.addElement(table_row)
            document.text.addElement(table)
            continue
        if (block.text or "").strip():
            document.text.addElement(P(text=block.text or ""))
    output = io.BytesIO()
    try:
        document.save(output, addsuffix=False)
    except Exception as exc:
        raise ExporterError(f"Could not create the ODT document: {exc}") from exc
    return output.getvalue()


@register_exporter("odt")
def export_odt(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is None or ctx.document.format != "odt":
        return _fallback_odt(ctx)
    done_blocks = [block for block in ctx.blocks if block.status == "done" and block.translatable]
    for block in done_blocks:
        if not block.attrs.get("odt_path"):
            raise ExporterError("This ODT does not contain source locations for all translated blocks.")
    if not done_blocks:
        return ctx.source_bytes
    try:
        with open_archive(ctx.source_bytes) as archive:
            content_xml = archive.read("content.xml")
            root = etree.fromstring(content_xml)
            for block in done_blocks:
                element = _resolve(root, block.attrs.get("odt_path") or [])
                if element is None:
                    continue
                if block.type == "table":
                    _replace_table(element, block.rows or [])
                else:
                    _replace_text(element, block.text or "")
            replacement = etree.tostring(
                root,
                xml_declaration=True,
                encoding="UTF-8",
                standalone=True,
            )
            names = archive.namelist()
    except ExporterError:
        raise
    except Exception as exc:
        raise ExporterError(f"Could not rebuild the original ODT: {exc}") from exc
    first_stored = ("mimetype",) if "mimetype" in names else ()
    return rebuild_archive(ctx.source_bytes, {"content.xml": replacement}, first_stored=first_stored)
