"""OCR fallback for scanned PDF pages and image uploads.

RapidOCR (ONNX, CPU) is the bundled engine. If the optional ``pytesseract``
package and the ``tesseract`` binary are present, they are preferred because
Tesseract supports a much wider range of OCR languages.
"""

from __future__ import annotations

import os

# ONNX Runtime telemetry guard. Keep these lines ahead of every other import in
# this module: ``rapidocr`` must never be loaded before telemetry is disabled.
os.environ.setdefault("ORT_DISABLE_TELEMETRY", "1")
from app.telemetry import disable_onnxruntime_telemetry as _disable_onnxruntime_telemetry  # noqa: E402

_disable_onnxruntime_telemetry()

import io  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import threading  # noqa: E402
from typing import Any  # noqa: E402

from app.parsers.base import ParserError  # noqa: E402


class OCRUnavailableError(ParserError):
    pass


_LOCK = threading.Lock()
_RAPID_ENGINE: Any | None = None
_RAPID_IMPORT_FAILED = False


def _tesseract_available() -> bool:
    if not shutil.which("tesseract"):
        return False
    try:
        import pytesseract  # type: ignore  # noqa: F401
    except Exception:
        return False
    return True


def engine_available() -> bool:
    if _tesseract_available():
        return True
    _disable_onnxruntime_telemetry()
    try:
        from rapidocr import RapidOCR  # type: ignore  # noqa: F401
    except Exception:
        return False
    return True


def engine_name() -> str:
    if _tesseract_available():
        return "tesseract"
    if engine_available():
        return "rapidocr"
    return "none"


def _get_rapid_engine() -> Any:
    global _RAPID_ENGINE, _RAPID_IMPORT_FAILED
    if _RAPID_ENGINE is not None:
        return _RAPID_ENGINE
    with _LOCK:
        if _RAPID_ENGINE is not None:
            return _RAPID_ENGINE
        if _RAPID_IMPORT_FAILED:
            raise OCRUnavailableError(
                "OCR engine is unavailable. Install the backend requirements "
                "(rapidocr + onnxruntime) or install Tesseract and pytesseract."
            )
        # Re-assert the guard immediately before RapidOCR initialises ONNX Runtime.
        _disable_onnxruntime_telemetry()
        try:
            from rapidocr import RapidOCR

            _RAPID_ENGINE = RapidOCR()
        except Exception as exc:  # pragma: no cover - depends on optional install
            _RAPID_IMPORT_FAILED = True
            raise OCRUnavailableError(
                "OCR engine could not be initialised. Install the backend requirements "
                f"(rapidocr + onnxruntime) or install Tesseract. Details: {exc}"
            ) from exc
    return _RAPID_ENGINE


def _normalize_ocr_lines(lines: list[str]) -> list[str]:
    cleaned: list[str] = []
    for line in lines:
        line = re.sub(r"[ \t]+", " ", str(line)).strip()
        if line:
            cleaned.append(line)
    return cleaned


def _ocr_with_tesseract(image: Any) -> list[tuple[str, tuple[float, float, float, float]]]:
    import pytesseract  # type: ignore

    langs = os.environ.get("GLOSSARIA_OCR_LANGS") or os.environ.get("OCR_LANGS") or "eng"
    data = pytesseract.image_to_data(image, lang=langs, output_type=pytesseract.Output.DICT)
    lines: dict[tuple[int, int, int], list[str]] = {}
    boxes: dict[tuple[int, int, int], list[tuple[int, int, int, int]]] = {}
    for i, text in enumerate(data.get("text", [])):
        word = (text or "").strip()
        if not word:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
        boxes.setdefault(key, []).append(
            (data["left"][i], data["top"][i], data["width"][i], data["height"][i])
        )
    result: list[tuple[str, tuple[float, float, float, float]]] = []
    for key, words in lines.items():
        b = boxes[key]
        x0 = min(x for x, y, w, h in b)
        y0 = min(y for x, y, w, h in b)
        x1 = max(x + w for x, y, w, h in b)
        y1 = max(y + h for x, y, w, h in b)
        result.append((" ".join(words), (float(x0), float(y0), float(x1), float(y1))))
    return result


def _ocr_rapid(image: Any) -> list[tuple[str, tuple[float, float, float, float]]]:
    engine = _get_rapid_engine()
    try:
        result = engine(image)
    except Exception as exc:
        raise ParserError(f"OCR failed while reading the image: {exc}") from exc
    items: list[tuple[str, tuple[float, float, float, float]]] = []
    txts = getattr(result, "txts", None)
    boxes = getattr(result, "boxes", None)
    if txts is None and isinstance(result, (list, tuple)):
        # Older RapidOCR releases return a list of [box, text, score].
        for entry in result:
            try:
                box, text = entry[0], entry[1]
                xs = [float(p[0]) for p in box]
                ys = [float(p[1]) for p in box]
                items.append((str(text), (min(xs), min(ys), max(xs), max(ys))))
            except Exception:
                continue
        return items
    lines = list(txts or [])
    boxes = list(boxes) if boxes is not None else []
    for index, text in enumerate(lines):
        box = boxes[index] if index < len(boxes) else None
        bbox = (0.0, float(index * 40), 1.0, float(index * 40 + 20))
        try:
            if box is not None:
                xs = [float(p[0]) for p in box]
                ys = [float(p[1]) for p in box]
                bbox = (min(xs), min(ys), max(xs), max(ys))
        except Exception:
            pass
        items.append((str(text), bbox))
    return items


def _group_paragraph_items(
    items: list[tuple[str, tuple[float, float, float, float]]],
) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Join OCR lines into paragraphs, keeping each paragraph's bounding box."""
    if not items:
        return []
    items = sorted(items, key=lambda item: (item[1][1], item[1][0]))
    heights = sorted(max(1.0, box[3] - box[1]) for _, box in items)
    median_height = heights[len(heights) // 2] if heights else 20.0
    paragraphs: list[list[tuple[str, tuple[float, float, float, float]]]] = []
    current: list[tuple[str, tuple[float, float, float, float]]] = []
    last_box: tuple[float, float, float, float] | None = None
    for text, box in items:
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            continue
        if last_box is not None and current:
            gap = box[1] - last_box[3]
            prev_text = current[-1][0] if current else ""
            prev_ends_sentence = bool(re.search(r"[.!?。！？:：;；]$", prev_text))
            if gap > median_height * 0.85 and (gap > median_height * 1.25 or prev_ends_sentence):
                paragraphs.append(current)
                current = []
        current.append((text, box))
        last_box = box
    if current:
        paragraphs.append(current)
    result: list[tuple[str, tuple[float, float, float, float]]] = []
    for paragraph in paragraphs:
        text = " ".join(line for line, _ in paragraph).strip()
        if not text:
            continue
        bbox = (
            min(box[0] for _, box in paragraph),
            min(box[1] for _, box in paragraph),
            max(box[2] for _, box in paragraph),
            max(box[3] for _, box in paragraph),
        )
        result.append((text, bbox))
    return result


def _group_paragraphs(items: list[tuple[str, tuple[float, float, float, float]]]) -> list[str]:
    """Join OCR lines into paragraphs using vertical gaps and sentence endings."""
    return [text for text, _ in _group_paragraph_items(items)]


def ocr_image_lines(image: Any) -> list[str]:
    """Return OCR text lines for a PIL image."""
    if _tesseract_available():
        return [text for text, _ in _ocr_with_tesseract(image)]
    return [text for text, _ in _ocr_rapid(image)]


def ocr_image_paragraphs(image: Any) -> list[str]:
    if _tesseract_available():
        items = _ocr_with_tesseract(image)
    else:
        items = _ocr_rapid(image)
    paragraphs = _group_paragraphs(items)
    if not paragraphs:
        raw_lines = _normalize_ocr_lines([text for text, _ in items])
        if raw_lines:
            return ["\n".join(raw_lines)]
    return paragraphs


def ocr_image_paragraph_boxes(
    image: Any,
) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Return OCR paragraphs together with their bounding boxes for in-place export."""
    if _tesseract_available():
        items = _ocr_with_tesseract(image)
    else:
        items = _ocr_rapid(image)
    grouped = _group_paragraph_items(items)
    if not grouped:
        raw_lines = _normalize_ocr_lines([text for text, _ in items])
        if raw_lines and items:
            bbox = (
                min(box[0] for _, box in items),
                min(box[1] for _, box in items),
                max(box[2] for _, box in items),
                max(box[3] for _, box in items),
            )
            return [("\n".join(raw_lines), bbox)]
    return grouped


def ocr_bytes(data: bytes) -> list[str]:
    """OCR encoded image bytes and return paragraph strings."""
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(data))
        image.load()
    except Exception as exc:
        raise ParserError(f"Could not read the image for OCR: {exc}") from exc
    return ocr_image_paragraphs(image)
