"""Word (.docx) exporter."""

from __future__ import annotations

import io
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from app.exporters.base import ExportContext, ExporterError, register_exporter
from app.exporters.docx_inplace import export_docx_inplace
from app.exporters.helpers import (
    ListCounter,
    is_rtl_language,
    subtitle_time_range,
    table_rows,
)

_HEADING_SIZES = {1: 22, 2: 17, 3: 14, 4: 12.5, 5: 11.5, 6: 11, 7: 10.5, 8: 10, 9: 10}


def _add_text(paragraph, text: str, *, bold: bool = False, italic: bool = False,
              size: float | None = None, font: str | None = None,
              color: RGBColor | None = None) -> None:
    lines = (text or "").split("\n")
    for index, line in enumerate(lines):
        if index:
            paragraph.add_run().add_break()
        run = paragraph.add_run(line)
        run.bold = bold if bold else None
        run.italic = italic if italic else None
        if size:
            run.font.size = Pt(size)
        if font:
            run.font.name = font
            rpr = run._r.get_or_add_rPr()
            rfonts = rpr.rFonts
            if rfonts is None:
                rfonts = OxmlElement("w:rFonts")
                rpr.insert(0, rfonts)
            for attr in ("w:ascii", "w:hAnsi", "w:cs"):
                rfonts.set(qn(attr), font)
        if color is not None:
            run.font.color.rgb = color


def _set_cell_text(cell, text: str, *, bold: bool, size: float, rtl: bool) -> None:
    cell.text = ""
    paragraph = cell.paragraphs[0]
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.line_spacing = 1.08
    if rtl:
        paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    lines = (text or "").split("\n")
    for index, line in enumerate(lines):
        if index:
            paragraph.add_run().add_break()
        run = paragraph.add_run(line)
        run.font.size = Pt(size)
        if bold:
            run.bold = True


def _add_table(doc: Document, block, *, rtl: bool) -> None:
    rows = table_rows(block)
    if not rows:
        return
    width = len(rows[0])
    table = doc.add_table(rows=len(rows), cols=width)
    try:
        table.style = doc.styles["Table Grid"]
    except KeyError:
        pass
    table.autofit = True
    try:
        header_rows = max(0, min(len(rows), int(block.attrs.get("header_rows") or 0)))
    except (TypeError, ValueError):
        header_rows = 0
    for row_index, row in enumerate(rows):
        is_header = row_index < header_rows
        for column_index, value in enumerate(row):
            cell = table.cell(row_index, column_index)
            _set_cell_text(cell, value, bold=is_header, size=9.5, rtl=rtl)
        if is_header:
            try:
                tr_pr = table.rows[row_index]._tr.get_or_add_trPr()
                marker = OxmlElement("w:tblHeader")
                marker.set(qn("w:val"), "true")
                tr_pr.append(marker)
            except Exception:
                pass
    # Small spacer after the table keeps consecutive tables visually distinct.
    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(2)
    spacer.paragraph_format.space_before = Pt(0)
    if not spacer.runs:
        spacer.add_run("").font.size = Pt(4)


def _setup_styles(doc: Document) -> None:
    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(8)
    normal.paragraph_format.line_spacing = 1.15
    # Make the complex-script font match the western font for non-Latin targets.
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.rFonts
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:cs"), "Calibri")
    for level in range(1, 10):
        try:
            style = styles[f"Heading {level}"]
        except KeyError:
            continue
        style.font.name = "Georgia"
        style.font.size = Pt(_HEADING_SIZES.get(level, 11))
        style.font.bold = True
        style.font.color.rgb = RGBColor(0x1F, 0x1B, 0x16)
        style.paragraph_format.space_before = Pt(14 if level <= 3 else 10)
        style.paragraph_format.space_after = Pt(5)
        style.paragraph_format.keep_with_next = True
        try:
            heading_rpr = style.element.get_or_add_rPr()
            heading_fonts = heading_rpr.rFonts
            if heading_fonts is None:
                heading_fonts = OxmlElement("w:rFonts")
                heading_rpr.insert(0, heading_fonts)
            heading_fonts.set(qn("w:ascii"), "Georgia")
            heading_fonts.set(qn("w:hAnsi"), "Georgia")
        except Exception:
            pass
    for name in ("Quote", "Intense Quote"):
        try:
            style = styles[name]
            style.font.name = "Georgia"
            style.font.italic = True
            style.font.color.rgb = RGBColor(0x4E, 0x47, 0x3D)
            style.paragraph_format.left_indent = Cm(0.7)
            style.paragraph_format.right_indent = Cm(0.4)
        except KeyError:
            pass
    try:
        caption = styles["Caption"]
        caption.font.name = "Calibri"
        caption.font.size = Pt(9.5)
        caption.font.italic = True
        caption.font.color.rgb = RGBColor(0x6D, 0x64, 0x58)
    except KeyError:
        pass


@register_exporter("docx")
def export_docx(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format == "docx":
        try:
            return export_docx_inplace(ctx)
        except ExporterError:
            pass
    try:
        doc = Document()
    except Exception as exc:  # pragma: no cover
        raise ExporterError(f"Could not create the Word document: {exc}") from exc
    rtl = is_rtl_language(ctx.target_language)
    _setup_styles(doc)
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.left_margin = Cm(2.2)
    section.right_margin = Cm(2.2)
    section.top_margin = Cm(2.0)
    section.bottom_margin = Cm(2.0)
    doc.core_properties.title = ctx.title
    doc.core_properties.generator = "Glossaria"
    try:
        doc.core_properties.language = ctx.target_language or "en-US"
    except Exception:
        pass

    counter = ListCounter()
    last_was_table = False
    for block in ctx.blocks:
        kind = block.type
        if kind != "list_item":
            counter.reset()
        last_was_table = False
        if kind == "heading":
            text = re.sub(r"\s+", " ", (block.text or "").strip())
            if not text:
                continue
            level = max(1, min(9, int(block.level or 1)))
            paragraph = doc.add_heading("", level=level)
            run = paragraph.add_run(text)
            if rtl:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif kind == "paragraph":
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            paragraph = doc.add_paragraph()
            _add_text(paragraph, text)
            if rtl:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif kind == "quote":
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            try:
                paragraph = doc.add_paragraph(style="Quote")
            except KeyError:
                paragraph = doc.add_paragraph()
            _add_text(paragraph, text)
            if rtl:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif kind == "caption":
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            try:
                paragraph = doc.add_paragraph(style="Caption")
            except KeyError:
                paragraph = doc.add_paragraph()
            _add_text(paragraph, text)
            if rtl:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif kind == "list_item":
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            marker = counter.marker(block)
            level = max(1, min(9, int(block.level or 1)))
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Cm(0.75 * level + 0.35)
            paragraph.paragraph_format.first_line_indent = Cm(-0.55)
            paragraph.paragraph_format.space_after = Pt(4)
            try:
                paragraph.paragraph_format.tab_stops.add_tab_stop(Cm(0.75 * level + 0.35))
            except Exception:
                pass
            _add_text(paragraph, f"{marker}\t{text}")
            if rtl:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif kind == "table":
            _add_table(doc, block, rtl=rtl)
            last_was_table = True
        elif kind == "code":
            content = (block.text or "").strip("\n")
            if not content.strip():
                continue
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Cm(0.35)
            paragraph.paragraph_format.space_before = Pt(4)
            paragraph.paragraph_format.space_after = Pt(10)
            paragraph.paragraph_format.line_spacing = 1.0
            paragraph.paragraph_format.keep_together = True
            _add_text(paragraph, content, size=9, font="Consolas", color=RGBColor(0x33, 0x30, 0x2B))
            if rtl:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.LEFT
        elif kind == "subtitle":
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.space_after = Pt(10)
            time_range = subtitle_time_range(block, sep=".")
            if time_range:
                run = paragraph.add_run(time_range)
                run.bold = True
                run.font.size = Pt(8.5)
                run.font.name = "Consolas"
                run.font.color.rgb = RGBColor(0x8A, 0x7C, 0x67)
                paragraph.add_run().add_break()
            _add_text(paragraph, text)
            if rtl:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif kind == "key_value":
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            paragraph = doc.add_paragraph()
            if block.key_path and not block.attrs.get("definition_term"):
                key_run = paragraph.add_run(str(block.key_path) + "  ")
                key_run.bold = True
                key_run.font.size = Pt(8.5)
                key_run.font.name = "Consolas"
                key_run.font.color.rgb = RGBColor(0x8A, 0x67, 0x27)
            _add_text(paragraph, text)
            if rtl:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        else:
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            paragraph = doc.add_paragraph()
            _add_text(paragraph, text)
            if rtl:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT

    if last_was_table:
        doc.add_paragraph()
    output = io.BytesIO()
    try:
        doc.save(output)
    except Exception as exc:
        raise ExporterError(f"Could not save the Word document: {exc}") from exc
    return output.getvalue()
