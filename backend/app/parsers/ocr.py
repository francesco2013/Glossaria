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
import queue  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import threading  # noqa: E402
from concurrent.futures import ThreadPoolExecutor, as_completed  # noqa: E402
from typing import Any, Callable  # noqa: E402

from app.parsers.base import ParseCancelledError, ParserError  # noqa: E402


class OCRUnavailableError(ParserError):
    pass


_LOCK = threading.Lock()
_RAPID_ENGINE: Any | None = None
_RAPID_WORKERS: list[Any] = []
_RAPID_IMPORT_FAILED = False


def _env_int(name: str, default: int, *, minimum: int = 1, maximum: int = 4096) -> int:
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, value))


def _env_bool(name: str, default: bool) -> bool:
    raw = (os.environ.get(name) or "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def ocr_worker_count(task_count: int = 1) -> int:
    """Return the bounded number of parallel OCR workers to use."""
    cpu = os.cpu_count() or 1
    default_workers = max(1, min(4, cpu))
    configured = _env_int("GLOSSARIA_OCR_WORKERS", default_workers, minimum=1, maximum=8)
    return max(1, min(configured, max(1, task_count)))


def _rapid_params(intra_threads: int) -> dict[str, Any]:
    """Return tuned RapidOCR/ONNX Runtime parameters for fast, accurate CPU OCR."""
    return {
        "Global.use_cls": _env_bool("GLOSSARIA_OCR_USE_CLS", False),
        "Det.limit_type": "max",
        "Det.limit_side_len": _env_int("GLOSSARIA_OCR_DET_MAX_SIDE", 736, minimum=320, maximum=2048),
        "Rec.rec_batch_num": _env_int("GLOSSARIA_OCR_REC_BATCH", 16, minimum=1, maximum=64),
        "EngineConfig.onnxruntime.enable_cpu_mem_arena": True,
        "EngineConfig.onnxruntime.intra_op_num_threads": max(1, int(intra_threads)),
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
    }


def _build_rapid_engine(intra_threads: int) -> Any:
    _disable_onnxruntime_telemetry()
    from rapidocr import RapidOCR

    try:
        return RapidOCR(params=_rapid_params(intra_threads))
    except TypeError:
        # Older RapidOCR signatures without params support.
        return RapidOCR()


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
        try:
            threads = max(1, min(4, os.cpu_count() or 1))
            _RAPID_ENGINE = _build_rapid_engine(threads)
        except Exception as exc:  # pragma: no cover - depends on optional install
            _RAPID_IMPORT_FAILED = True
            raise OCRUnavailableError(
                "OCR engine could not be initialised. Install the backend requirements "
                f"(rapidocr + onnxruntime) or install Tesseract. Details: {exc}"
            ) from exc
    return _RAPID_ENGINE


def _get_rapid_workers(count: int) -> list[Any]:
    """Return ``count`` cached single-threaded RapidOCR engines for parallel pages."""
    global _RAPID_IMPORT_FAILED
    target = max(1, count)
    if len(_RAPID_WORKERS) >= target:
        return _RAPID_WORKERS[:target]
    with _LOCK:
        if _RAPID_IMPORT_FAILED:
            raise OCRUnavailableError(
                "OCR engine is unavailable. Install the backend requirements "
                "(rapidocr + onnxruntime) or install Tesseract and pytesseract."
            )
        try:
            while len(_RAPID_WORKERS) < target:
                _RAPID_WORKERS.append(_build_rapid_engine(1))
        except Exception as exc:  # pragma: no cover - depends on optional install
            if not _RAPID_WORKERS:
                _RAPID_IMPORT_FAILED = True
            raise OCRUnavailableError(
                "OCR engine could not be initialised. Install the backend requirements "
                f"(rapidocr + onnxruntime) or install Tesseract. Details: {exc}"
            ) from exc
        return _RAPID_WORKERS[:target]


def _normalize_ocr_lines(lines: list[str]) -> list[str]:
    cleaned: list[str] = []
    for line in lines:
        line = re.sub(r"[ \t]+", " ", str(line)).strip()
        if line:
            cleaned.append(line)
    return cleaned


def _crop_whitespace_array(arr: Any) -> tuple[Any, int, int]:
    """Trim large uniform white margins from an RGB numpy array, returning (cropped, x0, y0)."""
    try:
        import numpy as np

        if not isinstance(arr, np.ndarray) or arr.ndim < 2:
            return arr, 0, 0
        height, width = arr.shape[:2]
        if height < 120 or width < 120:
            return arr, 0, 0
        sub = arr[::4, ::4]
        if sub.ndim == 3:
            non_white = sub.min(axis=2) < 245
        else:
            non_white = sub < 245
        ys, xs = np.nonzero(non_white)
        if ys.size == 0:
            return arr, 0, 0
        pad = 16
        y0 = max(0, int(ys.min()) * 4 - pad)
        y1 = min(height, int(ys.max()) * 4 + 4 + pad)
        x0 = max(0, int(xs.min()) * 4 - pad)
        x1 = min(width, int(xs.max()) * 4 + 4 + pad)
        cropped_area = (y1 - y0) * (x1 - x0)
        if cropped_area <= 0 or cropped_area >= int(height * width * 0.85):
            return arr, 0, 0
        return arr[y0:y1, x0:x1], x0, y0
    except Exception:
        return arr, 0, 0


def _ocr_with_tesseract(
    image: Any,
    *,
    single_thread: bool = False,
) -> list[tuple[str, tuple[float, float, float, float]]]:
    import pytesseract  # type: ignore

    langs = os.environ.get("GLOSSARIA_OCR_LANGS") or os.environ.get("OCR_LANGS") or "eng"
    config = "--oem 1"
    prev_omp = None
    if single_thread and "OMP_THREAD_LIMIT" not in os.environ:
        prev_omp = os.environ.get("OMP_THREAD_LIMIT")
        os.environ["OMP_THREAD_LIMIT"] = "1"
    try:
        data = pytesseract.image_to_data(
            image,
            lang=langs,
            config=config,
            output_type=pytesseract.Output.DICT,
        )
    finally:
        if single_thread and prev_omp is None and os.environ.get("OMP_THREAD_LIMIT") == "1":
            os.environ.pop("OMP_THREAD_LIMIT", None)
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


def _ocr_rapid(
    image: Any,
    *,
    engine: Any | None = None,
) -> list[tuple[str, tuple[float, float, float, float]]]:
    active_engine = engine if engine is not None else _get_rapid_engine()
    cropped, off_x, off_y = _crop_whitespace_array(image)
    try:
        result = active_engine(cropped)
    except Exception as exc:
        raise ParserError(f"OCR failed while reading the image: {exc}") from exc
    items: list[tuple[str, tuple[float, float, float, float]]] = []
    txts = getattr(result, "txts", None)
    boxes = getattr(result, "boxes", None)
    if txts is None and isinstance(result, (list, tuple)):
        for entry in result:
            try:
                box, text = entry[0], entry[1]
                xs = [float(p[0]) + off_x for p in box]
                ys = [float(p[1]) + off_y for p in box]
                items.append((str(text), (min(xs), min(ys), max(xs), max(ys))))
            except Exception:
                continue
        return items
    lines = list(txts or [])
    boxes = list(boxes) if boxes is not None else []
    for index, text in enumerate(lines):
        box = boxes[index] if index < len(boxes) else None
        bbox = (float(off_x), float(index * 40 + off_y), float(1 + off_x), float(index * 40 + 20 + off_y))
        try:
            if box is not None:
                xs = [float(p[0]) + off_x for p in box]
                ys = [float(p[1]) + off_y for p in box]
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


def _items_to_paragraphs(
    items: list[tuple[str, tuple[float, float, float, float]]],
) -> list[str]:
    paragraphs = _group_paragraphs(items)
    if not paragraphs:
        raw_lines = _normalize_ocr_lines([text for text, _ in items])
        if raw_lines:
            return ["\n".join(raw_lines)]
    return paragraphs


def ocr_image_lines(image: Any) -> list[str]:
    """Return OCR text lines for a PIL image or numpy array."""
    if _tesseract_available():
        return [text for text, _ in _ocr_with_tesseract(image)]
    return [text for text, _ in _ocr_rapid(image)]


def ocr_image_paragraphs(image: Any) -> list[str]:
    if _tesseract_available():
        items = _ocr_with_tesseract(image)
    else:
        items = _ocr_rapid(image)
    return _items_to_paragraphs(items)


def ocr_images_paragraphs_parallel(
    pages: list[tuple[int, Any]],
    *,
    on_page_done: Callable[[int, int, int], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[int, tuple[list[str], Exception | None]]:
    """Run OCR on multiple ``(page_no, image)`` items in parallel.

    Returns a mapping ``page_no -> (paragraphs, error)`` and invokes
    ``on_page_done(page_no, completed_count, total_count)`` as each page finishes.
    """
    total = len(pages)
    if total == 0:
        return {}
    results: dict[int, tuple[list[str], Exception | None]] = {}
    if total == 1:
        page_no, image = pages[0]
        if cancel_event is not None and cancel_event.is_set():
            raise ParseCancelledError("Document parsing was cancelled.")
        try:
            paragraphs = ocr_image_paragraphs(image)
            results[page_no] = (paragraphs, None)
        except Exception as exc:
            results[page_no] = ([], exc)
        if on_page_done is not None:
            on_page_done(page_no, 1, 1)
        return results

    workers = ocr_worker_count(total)
    use_tesseract = _tesseract_available()
    engine_queue: queue.Queue[Any] | None = None
    if not use_tesseract:
        pool = _get_rapid_workers(workers)
        engine_queue = queue.Queue()
        for eng in pool:
            engine_queue.put(eng)

    def _run_one(page_no: int, image: Any) -> tuple[int, list[str], Exception | None]:
        if cancel_event is not None and cancel_event.is_set():
            raise ParseCancelledError("Document parsing was cancelled.")
        if use_tesseract:
            try:
                items = _ocr_with_tesseract(image, single_thread=True)
                return page_no, _items_to_paragraphs(items), None
            except Exception as exc:
                return page_no, [], exc
        assert engine_queue is not None
        eng = engine_queue.get()
        try:
            if cancel_event is not None and cancel_event.is_set():
                raise ParseCancelledError("Document parsing was cancelled.")
            items = _ocr_rapid(image, engine=eng)
            return page_no, _items_to_paragraphs(items), None
        except ParseCancelledError:
            raise
        except Exception as exc:
            return page_no, [], exc
        finally:
            engine_queue.put(eng)

    completed = 0
    with ThreadPoolExecutor(max_workers=workers) as executor:
        future_map = {
            executor.submit(_run_one, page_no, image): page_no
            for page_no, image in pages
        }
        try:
            for future in as_completed(future_map):
                if cancel_event is not None and cancel_event.is_set():
                    for pending in future_map:
                        pending.cancel()
                    raise ParseCancelledError("Document parsing was cancelled.")
                page_no, paragraphs, err = future.result()
                results[page_no] = (paragraphs, err)
                completed += 1
                if on_page_done is not None:
                    on_page_done(page_no, completed, total)
        except ParseCancelledError:
            for pending in future_map:
                pending.cancel()
            raise
    return results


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
