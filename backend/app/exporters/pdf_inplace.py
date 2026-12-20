"""In-place PDF exporter using PyMuPDF redaction and text re-insertion."""

from __future__ import annotations

import hashlib
import os
import re

from app.exporters.base import ExportContext, ExporterError
from app.models import OutputBlock

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
_HIRAGANA_KATAKANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_LATIN_FONT_ALIASES = {
    (False, False): "notos",
    (True, False): "notosbo",
    (False, True): "notosit",
    (True, True): "notosbi",
}
_SYSTEM_FONT_CANDIDATES = {
    (False, False): (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/opentype/unifont/unifont.otf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
    ),
    (True, False): (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/opentype/unifont/unifont.otf",
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ),
    (False, True): (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf",
        "/usr/share/fonts/opentype/unifont/unifont.otf",
        "C:/Windows/Fonts/segoeui.ttf",
    ),
    (True, True): (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldOblique.ttf",
        "/usr/share/fonts/opentype/unifont/unifont.otf",
        "C:/Windows/Fonts/segoeuiz.ttf",
    ),
}


def _coverage(font: object, text: str) -> tuple[bool, int]:
    chars = {ord(char) for char in text if not char.isspace()}
    if not chars:
        return True, 0
    missing = sum(1 for code in chars if not font.has_glyph(code))
    return missing == 0, missing


def _cjk_alias(text: str) -> str | None:
    if not _CJK_RE.search(text):
        return None
    if _HIRAGANA_KATAKANA_RE.search(text):
        return "japan"
    if _HANGUL_RE.search(text):
        return "korea"
    return "china-s"


def _resolve_font(text: str, *, bold: bool, italic: bool) -> tuple[str, str | None]:
    import pymupdf as fitz

    best: tuple[int, str, str | None] | None = None
    alias = _cjk_alias(text)
    alias_candidates = [alias] if alias else []
    alias_candidates.append(_LATIN_FONT_ALIASES[(bool(bold), bool(italic))])
    for name in alias_candidates:
        try:
            font = fitz.Font(name)
        except Exception:
            continue
        covered, missing = _coverage(font, text)
        if covered:
            return name, None
        if best is None or missing < best[0]:
            best = (missing, name, None)
    for path in _SYSTEM_FONT_CANDIDATES[(bool(bold), bool(italic))]:
        if not os.path.isfile(path):
            continue
        try:
            font = fitz.Font(fontfile=path)
        except Exception:
            continue
        covered, missing = _coverage(font, text)
        if covered:
            name = (
                "glossaria"
                + hashlib.md5(
                    path.encode("utf-8"), usedforsecurity=False
                ).hexdigest()[:8]
            )
            return name, path
        if best is None or missing < best[0]:
            name = (
                "glossaria"
                + hashlib.md5(
                    path.encode("utf-8"), usedforsecurity=False
                ).hexdigest()[:8]
            )
            best = (missing, name, path)
    if best is not None:
        return best[1], best[2]
    return "helv", None


def _pdf_color(value: int | None) -> tuple[float, float, float]:
    color = int(value or 0)
    return (
        ((color >> 16) & 0xFF) / 255.0,
        ((color >> 8) & 0xFF) / 255.0,
        (color & 0xFF) / 255.0,
    )


def _insert_fitted(
    page: object,
    rect: object,
    text: str,
    *,
    size: float,
    color: tuple[float, float, float],
    bold: bool,
    italic: bool,
    align: int,
    rotation: int,
) -> None:
    text = (text or "").strip()
    if not text:
        return
    fontname, fontfile = _resolve_font(text, bold=bold, italic=italic)
    minimum = 5.0
    current = max(minimum, float(size or 10.0))
    result = -1.0
    while current >= minimum:
        result = page.insert_textbox(
            rect,
            text,
            fontsize=current,
            fontname=fontname,
            fontfile=fontfile,
            color=color,
            align=max(0, min(2, int(align or 0))),
            rotate=int(rotation or 0),
        )
        if result >= 0:
            return
        current *= 0.92
    raise ExporterError("Translated text cannot fit in its original PDF text box.")


def _block_rect(block: OutputBlock):
    import pymupdf as fitz

    bbox = block.attrs.get("bbox")
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        return None
    try:
        rect = fitz.Rect(float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    except Exception:
        return None
    return rect if rect.is_valid and not rect.is_empty else None


def _page_operations(ctx: ExportContext) -> dict[int, list[OutputBlock]]:
    pages: dict[int, list[OutputBlock]] = {}
    for block in ctx.blocks:
        if block.status != "done":
            continue
        if block.attrs.get("ocr"):
            continue
        page_number = block.attrs.get("page")
        if not isinstance(page_number, int) or page_number < 1:
            continue
        if _block_rect(block) is None:
            continue
        pages.setdefault(page_number - 1, []).append(block)
    return pages


def export_pdf_inplace(ctx: ExportContext) -> bytes:
    try:
        import pymupdf as fitz
    except Exception as exc:  # pragma: no cover
        raise ExporterError("PDF export requires PyMuPDF.") from exc
    if ctx.source_bytes is None:
        raise ExporterError("The original PDF source is not available.")
    if ctx.document.format != "pdf":
        raise ExporterError("The original source is not a PDF document.")
    try:
        document = fitz.open(stream=ctx.source_bytes, filetype="pdf")
    except Exception as exc:
        raise ExporterError(f"Could not reopen the original PDF: {exc}") from exc
    try:
        pages = _page_operations(ctx)
        done_blocks = [
            block for block in ctx.blocks if block.status == "done" and block.translatable
        ]
        if any(block.attrs.get("ocr") or int(block.attrs.get("rotation", 0) or 0) != 0
               or _block_rect(block) is None for block in done_blocks):
            raise ExporterError("Some translated PDF blocks cannot be safely placed in the original layout.")
        if len(done_blocks) != sum(len(blocks) for blocks in pages.values()):
            raise ExporterError("Some translated PDF blocks have no valid page location.")
        for page_index, blocks in pages.items():
            if page_index < 0 or page_index >= document.page_count:
                raise ExporterError("A translated block has an invalid PDF page location.")
            page = document.load_page(page_index)
            operations: list[tuple[OutputBlock, object, str]] = []
            for block in blocks:
                if int(block.attrs.get("rotation", 0) or 0) != 0:
                    continue
                if block.type == "table":
                    cell_bboxes = block.attrs.get("cell_bboxes") or []
                    for row_index, values in enumerate(block.rows or []):
                        boxes = cell_bboxes[row_index] if row_index < len(cell_bboxes) else []
                        for column_index, value in enumerate(values):
                            if column_index >= len(boxes) or not boxes[column_index]:
                                if str(value).strip():
                                    raise ExporterError("A translated table cell has no PDF location.")
                                continue
                            try:
                                rect = fitz.Rect(*(float(v) for v in boxes[column_index]))
                            except Exception as exc:
                                raise ExporterError("A translated table cell has an invalid PDF location.") from exc
                            if not rect.is_valid or rect.is_empty:
                                raise ExporterError("A translated table cell has an invalid PDF location.")
                            page.add_redact_annot(rect, fill=False)
                            operations.append((block, rect, str(value)))
                    continue
                rect = _block_rect(block)
                if rect is None:
                    continue
                page.add_redact_annot(rect, fill=False)
                operations.append((block, rect, block.text or ""))
            if not operations:
                continue
            page.apply_redactions(
                images=fitz.PDF_REDACT_IMAGE_NONE,
                graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                text=fitz.PDF_REDACT_TEXT_REMOVE,
            )
            for block, rect, text in operations:
                if block.type == "table":
                    _insert_fitted(
                        page,
                        rect,
                        text,
                        size=9.0,
                        color=(0.0, 0.0, 0.0),
                        bold=False,
                        italic=False,
                        align=0,
                        rotation=0,
                    )
                else:
                    _insert_fitted(
                        page,
                        rect,
                        text,
                        size=float(block.attrs.get("size", 11.0) or 11.0),
                        color=_pdf_color(block.attrs.get("color")),
                        bold=bool(block.attrs.get("bold")),
                        italic=bool(block.attrs.get("italic")),
                        align=int(block.attrs.get("align", 0) or 0),
                        rotation=int(block.attrs.get("rotation", 0) or 0),
                    )
        if not pages:
            return ctx.source_bytes
        return document.tobytes()
    except ExporterError:
        raise
    except Exception as exc:
        raise ExporterError(f"Could not rebuild the original PDF: {exc}") from exc
    finally:
        try:
            document.close()
        except Exception:
            pass
