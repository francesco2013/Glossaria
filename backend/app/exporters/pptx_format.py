"""In-place PowerPoint exporter, with a minimal block-based fallback."""

from __future__ import annotations

import io

from app.exporters.base import ExportContext, ExporterError, register_exporter
from app.exporters.helpers import distribute_text
from app.parsers.utils import clean_text


def _shape_at_path(slide: object, path: list[int]) -> object | None:
    shapes = slide.shapes
    shape = None
    for depth, index in enumerate(path):
        try:
            shape = list(shapes)[index]
        except Exception:
            return None
        if depth < len(path) - 1:
            try:
                shapes = shape.shapes
            except Exception:
                return None
    return shape


def _set_paragraph_text(paragraph: object, translated: str) -> None:
    text = (translated or "").replace("\r", " ").replace("\n", " ")
    runs = list(paragraph.runs)
    if not runs:
        paragraph.text = text
        return
    chunks = distribute_text([run.text or "" for run in runs], text)
    for run, chunk in zip(runs, chunks):
        run.text = chunk


def _set_text_frame(text_frame: object, translated: str) -> None:
    paragraphs = list(text_frame.paragraphs)
    if not paragraphs:
        return
    lines = (translated or "").split("\n")
    if len(paragraphs) > 1 and len(lines) == len(paragraphs):
        for paragraph, line in zip(paragraphs, lines):
            _set_paragraph_text(paragraph, line)
        return
    normalized = (translated or "").replace("\r", " ").replace("\n", " ")
    runs = [run for paragraph in paragraphs for run in paragraph.runs]
    if not runs:
        paragraphs[0].text = normalized
        return
    chunks = distribute_text([run.text or "" for run in runs], normalized)
    for run, chunk in zip(runs, chunks):
        run.text = chunk


def _replace_table(shape: object, rows: list[list[str]]) -> None:
    table = shape.table
    for row_index, values in enumerate(rows):
        if row_index >= len(table.rows):
            break
        row = table.rows[row_index]
        for column_index, value in enumerate(values):
            if column_index >= len(row.cells):
                break
            _set_text_frame(row.cells[column_index].text_frame, str(value))


def export_pptx_inplace(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is None:
        raise ExporterError("The original PPTX source is not available.")
    if ctx.document.format != "pptx":
        raise ExporterError("The original source is not a PowerPoint presentation.")
    try:
        from pptx import Presentation
    except Exception as exc:  # pragma: no cover
        raise ExporterError("PowerPoint export requires python-pptx.") from exc
    done_blocks = [
        block
        for block in ctx.blocks
        if block.status == "done" and block.translatable
    ]
    for block in done_blocks:
        if not block.attrs.get("slide"):
            raise ExporterError("This PPTX does not contain source locations for all translated blocks.")
    if not done_blocks:
        return ctx.source_bytes
    try:
        presentation = Presentation(io.BytesIO(ctx.source_bytes))
    except Exception as exc:
        raise ExporterError(f"Could not reopen the original presentation: {exc}") from exc
    try:
        slides = list(presentation.slides)
        for block in done_blocks:
            slide_index = int(block.attrs.get("slide", 0) or 0) - 1
            if not (0 <= slide_index < len(slides)):
                continue
            slide = slides[slide_index]
            if block.attrs.get("speaker_notes"):
                if not slide.has_notes_slide:
                    continue
                notes_frame = slide.notes_slide.notes_text_frame
                if notes_frame is None:
                    continue
                paragraphs = list(notes_frame.paragraphs)
                line_index = int(block.attrs.get("pptx_notes_line", 0) or 0)
                if 0 <= line_index < len(paragraphs):
                    _set_paragraph_text(paragraphs[line_index], block.text or "")
                else:
                    _set_text_frame(notes_frame, block.text or "")
                continue
            path = block.attrs.get("pptx_shape_path")
            if not isinstance(path, list):
                continue
            shape = _shape_at_path(slide, path)
            if shape is None:
                continue
            if block.type == "table" and getattr(shape, "has_table", False):
                _replace_table(shape, block.rows or [])
                continue
            if not getattr(shape, "has_text_frame", False):
                continue
            paragraphs = list(shape.text_frame.paragraphs)
            paragraph_index = int(block.attrs.get("pptx_paragraph_index", 0) or 0)
            if 0 <= paragraph_index < len(paragraphs):
                _set_paragraph_text(paragraphs[paragraph_index], block.text or "")
        output = io.BytesIO()
        presentation.save(output)
        return output.getvalue()
    except ExporterError:
        raise
    except Exception as exc:
        raise ExporterError(f"Could not rebuild the original presentation: {exc}") from exc


def _fallback_pptx(ctx: ExportContext) -> bytes:
    try:
        from pptx import Presentation
        from pptx.util import Inches
    except Exception as exc:  # pragma: no cover
        raise ExporterError("PowerPoint export requires python-pptx.") from exc
    presentation = Presentation()
    layout = presentation.slide_layouts[5]
    blocks = [block for block in ctx.blocks if block.status in ("done", "kept")]
    if not blocks:
        blocks = list(ctx.blocks)
    slide = presentation.slides.add_slide(layout)
    if slide.shapes.title is not None:
        slide.shapes.title.text = ctx.title or "Translated document"
    textbox = slide.shapes.add_textbox(Inches(0.6), Inches(1.5), Inches(8.8), Inches(5.0))
    lines: list[str] = []
    for block in blocks:
        if block.type == "table":
            lines.extend(" | ".join(str(cell) for cell in row) for row in (block.rows or []))
        elif (block.text or "").strip():
            lines.append(block.text or "")
    textbox.text_frame.text = clean_text("\n".join(lines))
    output = io.BytesIO()
    presentation.save(output)
    return output.getvalue()


@register_exporter("pptx")
def export_pptx(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format == "pptx":
        try:
            return export_pptx_inplace(ctx)
        except ExporterError:
            pass
    return _fallback_pptx(ctx)
