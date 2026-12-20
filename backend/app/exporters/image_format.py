"""In-place image exporter for OCR'd images.

Text is replaced inside each OCR paragraph box; the original image pixels
outside those boxes are preserved. The original image format is retained.
"""

from __future__ import annotations

import io
import os
import re
from collections import Counter

from app.exporters.base import ExportContext, ExporterError, register_exporter
from app.models import OutputBlock

_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
_HIRAGANA_KATAKANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
_LATIN_ALIASES = {
    (False, False): "notos",
    (True, False): "notosbo",
    (False, True): "notosit",
    (True, True): "notosbi",
}
_SYSTEM_FONTS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/opentype/unifont/unifont.otf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)
_MEDIA_TYPES = {
    "PNG": "image/png",
    "JPEG": "image/jpeg",
    "WEBP": "image/webp",
    "BMP": "image/bmp",
    "TIFF": "image/tiff",
    "GIF": "image/gif",
}
_EXTENSIONS = {
    "PNG": "png",
    "JPEG": "jpg",
    "WEBP": "webp",
    "BMP": "bmp",
    "TIFF": "tiff",
    "GIF": "gif",
}


def _font_bytes(text: str, *, bold: bool = False, italic: bool = False) -> bytes | None:
    import pymupdf as fitz

    chars = {ord(char) for char in text if not char.isspace()}
    candidates: list[str] = []
    if _CJK_RE.search(text):
        if _HIRAGANA_KATAKANA_RE.search(text):
            candidates.append("japan")
        elif _HANGUL_RE.search(text):
            candidates.append("korea")
        else:
            candidates.append("china-s")
    candidates.append(_LATIN_ALIASES[(bool(bold), bool(italic))])
    for alias in candidates:
        try:
            font = fitz.Font(alias)
        except Exception:
            continue
        if not chars or all(font.has_glyph(code) for code in chars):
            try:
                return bytes(font.buffer)
            except Exception:
                continue
    for path in _SYSTEM_FONTS:
        if not os.path.isfile(path):
            continue
        try:
            font = fitz.Font(fontfile=path)
        except Exception:
            continue
        if not chars or all(font.has_glyph(code) for code in chars):
            try:
                with open(path, "rb") as handle:
                    return handle.read()
            except OSError:
                continue
    try:
        return bytes(fitz.Font("helv").buffer)
    except Exception:
        return None


def _background_color(image: object, box: tuple[int, int, int, int]) -> tuple[int, int, int]:
    crop = image.crop(box).convert("RGB")
    colors = crop.getcolors(maxcolors=200_000)
    if colors:
        return max(colors, key=lambda item: item[0])[1]
    return crop.getpixel((0, 0))


def _wrap_text(draw: object, text: str, font: object, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in (text or "").split("\n"):
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = words[0]
        for word in words[1:]:
            candidate = current + " " + word
            if draw.textlength(candidate, font=font) <= max_width:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines or [""]


def _draw_text_in_box(
    draw: object,
    image: object,
    box: tuple[int, int, int, int],
    text: str,
) -> None:
    from PIL import ImageFont

    x0, y0, x1, y1 = box
    width = max(1, x1 - x0)
    height = max(1, y1 - y0)
    background = _background_color(image, box)
    draw.rectangle(box, fill=background)
    if not text.strip():
        return
    luminance = 0.2126 * background[0] + 0.7152 * background[1] + 0.0722 * background[2]
    fill = (255, 255, 255) if luminance < 128 else (0, 0, 0)
    font_data = _font_bytes(text)
    if font_data is None:
        return
    chosen = None
    chosen_lines: list[str] = []
    for size in range(max(6, min(72, int(height * 0.8))), 5, -1):
        try:
            font = ImageFont.truetype(io.BytesIO(font_data), size)
        except Exception:
            continue
        lines = _wrap_text(draw, text, font, width - 4)
        line_height = size + 2
        total_height = line_height * len(lines)
        max_line = max((draw.textlength(line, font=font) for line in lines), default=0)
        if total_height <= height - 2 and max_line <= width - 4:
            chosen = font
            chosen_lines = lines
            break
    if chosen is None:
        try:
            chosen = ImageFont.truetype(io.BytesIO(font_data), 6)
        except Exception:
            return
        chosen_lines = _wrap_text(draw, text, chosen, width - 4)
    line_height = (chosen.size if hasattr(chosen, "size") else 6) + 2
    for index, line in enumerate(chosen_lines):
        draw.text((x0 + 2, y0 + 2 + index * line_height), line, font=chosen, fill=fill)


def _fallback_image(ctx: ExportContext) -> bytes:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except Exception as exc:  # pragma: no cover
        raise ExporterError("Image export requires Pillow.") from exc
    lines: list[str] = []
    for block in ctx.blocks:
        if block.status not in ("done", "kept"):
            continue
        if block.type == "table":
            lines.extend(" | ".join(str(cell) for cell in row) for row in (block.rows or []))
        elif (block.text or "").strip():
            lines.append(block.text or "")
    image = Image.new("RGB", (1400, max(200, 80 + len(lines) * 40)), "white")
    draw = ImageDraw.Draw(image)
    font_data = _font_bytes("\n".join(lines))
    try:
        font = ImageFont.truetype(io.BytesIO(font_data), 22) if font_data else ImageFont.load_default()
    except Exception:
        font = ImageFont.load_default()
    y = 30
    for line in lines:
        draw.text((30, y), line, font=font, fill=(0, 0, 0))
        y += 40
    ctx.output_extension = "png"
    ctx.output_media_type = "image/png"
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


@register_exporter("image")
def export_image(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is None or ctx.document.format != "image":
        return _fallback_image(ctx)
    try:
        from PIL import Image, ImageDraw
        from app.parsers.ocr import ocr_image_paragraph_boxes

        image = Image.open(io.BytesIO(ctx.source_bytes))
        image.load()
        original_format = image.format or "PNG"
        boxes = ocr_image_paragraph_boxes(image)
        if not boxes:
            return _fallback_image(ctx)
        draw = ImageDraw.Draw(image)
        width, height = image.size
        for index, output in enumerate(ctx.blocks):
            if output.status != "done" or not output.translatable or output.type == "code":
                continue
            if index >= len(boxes):
                break
            _text, raw_box = boxes[index]
            x0 = max(0, min(width, int(round(raw_box[0]))))
            y0 = max(0, min(height, int(round(raw_box[1]))))
            x1 = max(0, min(width, int(round(raw_box[2]))))
            y1 = max(0, min(height, int(round(raw_box[3]))))
            if x1 <= x0 or y1 <= y0:
                continue
            _draw_text_in_box(draw, image, (x0, y0, x1, y1), output.text or "")
        ctx.output_extension = _EXTENSIONS.get(original_format.upper(), "png")
        ctx.output_media_type = _MEDIA_TYPES.get(original_format.upper(), "image/png")
        output = io.BytesIO()
        image.save(output, format=original_format)
        return output.getvalue()
    except ExporterError:
        raise
    except Exception as exc:
        raise ExporterError(f"Could not rebuild the original image: {exc}") from exc
