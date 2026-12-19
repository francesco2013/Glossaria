"""Image OCR parser for PNG, JPEG, WebP, and other bitmap images."""

from __future__ import annotations

import io
import re

from app.models import Block
from app.parsers.base import ParserError, RawParse, register_parser
from app.parsers.ocr import OCRUnavailableError, ocr_image_paragraphs


@register_parser("image")
def parse_image(data: bytes, filename: str | None) -> RawParse:
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as exc:
        raise ParserError(f"Could not read the image file: {exc}") from exc
    try:
        paragraphs = ocr_image_paragraphs(image)
    except OCRUnavailableError as exc:
        raise ParserError(
            "OCR is required to read images, but the OCR engine is unavailable. "
            f"{exc}"
        ) from exc
    except ParserError:
        raise
    except Exception as exc:
        raise ParserError(f"OCR failed while reading the image: {exc}") from exc
    paragraphs = [re.sub(r"[ \t]+", " ", p).strip() for p in paragraphs if p and p.strip()]
    if not paragraphs:
        raise ParserError("No readable text was recognized in the image.")
    blocks = [Block(id="", type="paragraph", text=p, translatable=True) for p in paragraphs]
    return RawParse(
        blocks=blocks,
        warnings=["Text was extracted from the image with OCR and may contain recognition errors."],
        page_count=1,
    )
