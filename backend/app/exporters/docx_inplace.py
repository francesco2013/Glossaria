"""In-place DOCX exporter that edits the original WordprocessingML package."""

from __future__ import annotations

from lxml import etree

from app.exporters.archive import open_archive, rebuild_archive
from app.exporters.base import ExportContext, ExporterError
from app.exporters.helpers import distribute_text
from app.parsers.docx_xml import element_ancestor, resolve_path, w, XML_SPACE


def _paragraph_text_nodes(paragraph: object) -> list[object]:
    nodes = []
    for node in paragraph.iter(w("t")):
        if element_ancestor(node, w("txbxContent"), stop=paragraph) is not None:
            continue
        nodes.append(node)
    return nodes


def _set_paragraph_text(paragraph: object, translated: str) -> None:
    nodes = _paragraph_text_nodes(paragraph)
    if not nodes:
        return
    normalized = (translated or "").replace("\r", " ").replace("\n", " ")
    segments = [node.text or "" for node in nodes]
    chunks = distribute_text(segments, normalized)
    for node, chunk in zip(nodes, chunks):
        node.text = chunk
        if chunk and (chunk[:1].isspace() or chunk[-1:].isspace()):
            node.set(XML_SPACE, "preserve")


def _cell_paragraphs(cell: object) -> list[object]:
    paragraphs = []
    for paragraph in cell.iter(w("p")):
        if element_ancestor(paragraph, w("tbl"), stop=cell) is not None:
            continue
        if element_ancestor(paragraph, w("txbxContent"), stop=cell) is not None:
            continue
        paragraphs.append(paragraph)
    return paragraphs


def _set_cell_text(cell: object, translated: str) -> None:
    paragraphs = _cell_paragraphs(cell)
    if not paragraphs:
        return
    lines = (translated or "").split("\n")
    if len(paragraphs) > 1 and len(lines) == len(paragraphs):
        for paragraph, line in zip(paragraphs, lines):
            _set_paragraph_text(paragraph, line)
        return
    nodes = [node for paragraph in paragraphs for node in _paragraph_text_nodes(paragraph)]
    if not nodes:
        return
    normalized = (translated or "").replace("\r", " ").replace("\n", " ")
    chunks = distribute_text([node.text or "" for node in nodes], normalized)
    for node, chunk in zip(nodes, chunks):
        node.text = chunk
        if chunk and (chunk[:1].isspace() or chunk[-1:].isspace()):
            node.set(XML_SPACE, "preserve")


def _replace_table(root: object, block: object) -> None:
    table = resolve_path(root, block.attrs.get("docx_path") or [])
    if table is None or table.tag != w("tbl"):
        return
    direct_rows = list(table.findall(w("tr")))
    row_indices = block.attrs.get("docx_row_indices")
    if not isinstance(row_indices, list) or len(row_indices) != len(block.rows or []):
        row_indices = list(range(len(direct_rows)))
    for row_index, values in zip(row_indices, block.rows or []):
        if not isinstance(row_index, int) or not (0 <= row_index < len(direct_rows)):
            continue
        cells = direct_rows[row_index].findall(w("tc"))
        for cell, value in zip(cells, values):
            _set_cell_text(cell, str(value))


def _replace_paragraph(root: object, block: object) -> None:
    paragraph = resolve_path(root, block.attrs.get("docx_path") or [])
    if paragraph is None or paragraph.tag != w("p"):
        return
    _set_paragraph_text(paragraph, block.text or "")


def export_docx_inplace(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is None:
        raise ExporterError("The original DOCX source is not available.")
    if ctx.document.format != "docx":
        raise ExporterError("The original source is not a DOCX document.")
    translatable_done = [
        block
        for block in ctx.blocks
        if block.status == "done" and block.translatable
    ]
    for block in translatable_done:
        if not block.attrs.get("docx_part") or not block.attrs.get("docx_path"):
            raise ExporterError("This DOCX does not contain source locations for all translated blocks.")

    by_part: dict[str, list[object]] = {}
    for block in translatable_done:
        by_part.setdefault(str(block.attrs.get("docx_part")), []).append(block)
    if not by_part:
        return ctx.source_bytes

    replacements: dict[str, bytes] = {}
    with open_archive(ctx.source_bytes) as archive:
        names = set(archive.namelist())
        for part_name, blocks in by_part.items():
            if part_name not in names:
                continue
            try:
                root = etree.fromstring(archive.read(part_name))
                for block in blocks:
                    if block.type == "table":
                        _replace_table(root, block)
                    else:
                        _replace_paragraph(root, block)
                replacements[part_name] = etree.tostring(
                    root,
                    xml_declaration=True,
                    encoding="UTF-8",
                    standalone=True,
                )
            except Exception as exc:
                raise ExporterError(f"Could not update {part_name} in the original DOCX: {exc}") from exc
    if not replacements:
        return ctx.source_bytes
    return rebuild_archive(ctx.source_bytes, replacements)
