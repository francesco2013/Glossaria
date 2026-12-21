"""PDF parser: layout-aware text extraction plus OCR fallback for scanned pages."""

from __future__ import annotations

import io
import os
import re
import statistics
from typing import Any

from app.models import Block
from app.parsers.base import (
    ParseCancelledError,
    ParserError,
    RawParse,
    current_parse_cancel_event,
    is_parse_cancelled,
    register_parser,
    report_parse_progress,
)
from app.parsers.ocr import (
    OCRUnavailableError,
    ocr_image_paragraphs,
    ocr_images_paragraphs_parallel,
)

_DEFAULT_OCR_IMAGE_PARAGRAPHS = ocr_image_paragraphs


def _pdf_ocr_dpi() -> int:
    raw = (os.environ.get("GLOSSARIA_PDF_OCR_DPI") or "").strip()
    if raw:
        try:
            value = int(raw)
            return max(96, min(300, value))
        except ValueError:
            pass
    return 150

_BULLET_LINE_RE = re.compile(r"^\s*(?:[-*•●▪◦‣–—])\s+(.+)$")
_ORDERED_LINE_RE = re.compile(r"^\s*(\d{1,3})[.)]\s+(.+)$")
_MONO_RE = re.compile(
    r"mono|courier|consolas|menlo|monaco|inconsolata|source code|code new roman",
    re.IGNORECASE,
)
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")


def _is_cjk(char: str) -> bool:
    return bool(char and _CJK_RE.match(char))


def _join_lines(lines: list[str]) -> str:
    result = ""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        if not result:
            result = line
            continue
        if result.endswith("-") and len(result) > 1 and result[-2].isalpha() and line[:1].islower():
            result = result[:-1] + line
        elif _is_cjk(result[-1]) or _is_cjk(line[0]):
            result += line
        else:
            result += " " + line
    return re.sub(r"[ \t]+", " ", result).strip()


def _clean_cell(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r", "\n")
    parts = [re.sub(r"[ \t]+", " ", part).strip() for part in text.split("\n")]
    return "\n".join(part for part in parts if part).strip()


def _union_boxes(
    boxes: list[tuple[float, float, float, float]],
) -> tuple[float, float, float, float] | None:
    if not boxes:
        return None
    return (
        min(box[0] for box in boxes),
        min(box[1] for box in boxes),
        max(box[2] for box in boxes),
        max(box[3] for box in boxes),
    )


def _list_blocks_from_lines(
    lines: list[str],
    *,
    page: int,
    line_boxes: list[tuple[float, float, float, float]] | None = None,
    base_attrs: dict[str, Any] | None = None,
) -> tuple[list[Block], list[str], list[tuple[float, float, float, float]]]:
    """Split a text block into list items when lines start with bullets/numbers."""
    boxes = line_boxes or []
    items: list[tuple[bool, str, list[int]]] = []
    current_ordered = False
    current_lines: list[str] = []
    current_indices: list[int] = []
    remainder: list[str] = []
    remainder_indices: list[int] = []

    def flush() -> None:
        nonlocal current_lines, current_indices
        if current_lines:
            text = _join_lines(current_lines)
            if text:
                items.append((current_ordered, text, list(current_indices)))
            current_lines = []
            current_indices = []

    for line_index, line in enumerate(lines):
        bullet = _BULLET_LINE_RE.match(line)
        ordered = _ORDERED_LINE_RE.match(line)
        if bullet or ordered:
            flush()
            current_ordered = bool(ordered)
            current_lines = [ordered.group(2) if ordered else bullet.group(1)]  # type: ignore[union-attr]
            current_indices = [line_index]
        elif current_lines:
            # Continuation line of the current list item.
            current_lines.append(line)
            current_indices.append(line_index)
        else:
            remainder.append(line)
            remainder_indices.append(line_index)
    flush()
    blocks: list[Block] = []
    for ordered, text, indices in items:
        attrs = dict(base_attrs or {})
        attrs["page"] = page
        item_boxes = [boxes[index] for index in indices if index < len(boxes)]
        bbox = _union_boxes(item_boxes)
        if bbox:
            attrs["bbox"] = bbox
        if item_boxes:
            attrs["line_boxes"] = item_boxes
        blocks.append(
            Block(
                id="",
                type="list_item",
                text=text,
                ordered=ordered,
                level=1,
                translatable=True,
                attrs=attrs,
            )
        )
    remainder_boxes = [boxes[index] for index in remainder_indices if index < len(boxes)]
    return blocks, remainder, remainder_boxes


def _extract_tables(page: Any) -> list[dict[str, Any]]:
    tables: list[dict[str, Any]] = []
    try:
        finder = page.find_tables()
        found = getattr(finder, "tables", []) or []
    except Exception:
        return tables
    for table in found:
        try:
            matrix = table.extract() or []
        except Exception:
            continue
        rows: list[list[str]] = []
        cell_bboxes: list[list[tuple[float, float, float, float] | None]] = []
        row_objects = list(getattr(table, "rows", []) or [])
        for row_index, raw_row in enumerate(matrix):
            if raw_row is None:
                continue
            row = [_clean_cell(cell) for cell in raw_row]
            if any(cell.strip() for cell in row):
                rows.append(row)
                bboxes: list[tuple[float, float, float, float] | None] = []
                if row_index < len(row_objects):
                    try:
                        raw_boxes = list(getattr(row_objects[row_index], "cells", []) or [])
                    except Exception:
                        raw_boxes = []
                    for raw_box in raw_boxes:
                        try:
                            bboxes.append(tuple(float(v) for v in raw_box))
                        except Exception:
                            bboxes.append(None)
                cell_bboxes.append(bboxes)
        if not rows:
            continue
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
        for bboxes in cell_bboxes:
            bboxes.extend([None] * (width - len(bboxes)))
        header_rows = 0
        try:
            header = getattr(table, "header", None)
            if header is not None and getattr(header, "external", False):
                header_rows = 1
        except Exception:
            pass
        bbox = tuple(float(v) for v in table.bbox)
        tables.append(
            {
                "bbox": bbox,
                "rows": rows,
                "header_rows": header_rows,
                "cell_bboxes": cell_bboxes,
            }
        )
    return tables


def _extract_text_items(page: Any, page_no: int) -> list[dict[str, Any]]:
    try:
        data = page.get_text("dict", sort=True)
    except Exception:
        return []
    raw_blocks = data.get("blocks", []) or []
    weighted_sizes: list[tuple[float, int]] = []
    for block in raw_blocks:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []) or []:
            for span in line.get("spans", []) or []:
                text = span.get("text", "")
                stripped = text.strip()
                if stripped:
                    weighted_sizes.append((float(span.get("size", 10.0) or 10.0), len(stripped)))
    body_size = 11.0
    if weighted_sizes:
        weighted_sizes.sort(key=lambda item: item[0])
        total = sum(weight for _, weight in weighted_sizes)
        running = 0
        for size, weight in weighted_sizes:
            running += weight
            if running >= total / 2:
                body_size = size
                break
    items: list[dict[str, Any]] = []
    for block in raw_blocks:
        if block.get("type") != 0:
            continue
        lines: list[str] = []
        line_boxes: list[tuple[float, float, float, float]] = []
        fonts: list[str] = []
        sizes: list[float] = []
        colors: list[int] = []
        bold_chars = 0
        italic_chars = 0
        total_chars = 0
        rotations: list[int] = []
        for line in block.get("lines", []) or []:
            line_text_parts: list[str] = []
            direction = line.get("dir") or (1, 0)
            try:
                dx, dy = float(direction[0]), float(direction[1])
                rotations.append(0 if dx > 0 and abs(dy) < 1e-6 else 90)
            except Exception:
                pass
            for span in line.get("spans", []) or []:
                span_text = span.get("text", "") or ""
                line_text_parts.append(span_text)
                stripped = span_text.strip()
                if stripped:
                    font = str(span.get("font", "") or "")
                    fonts.extend([font] * len(stripped))
                    sizes.extend([float(span.get("size", body_size) or body_size)] * len(stripped))
                    if "bold" in font.lower() or int(span.get("flags", 0) or 0) & 16:
                        bold_chars += len(stripped)
                    if "italic" in font.lower() or int(span.get("flags", 0) or 0) & 2:
                        italic_chars += len(stripped)
                    try:
                        color = int(span.get("color", 0) or 0)
                        if color:
                            colors.extend([color] * len(stripped))
                    except Exception:
                        pass
                    total_chars += len(stripped)
            line_text = "".join(line_text_parts).strip()
            if line_text:
                lines.append(line_text)
                try:
                    line_box = tuple(float(v) for v in line.get("bbox", (0, 0, 0, 0)))
                    if line_box[2] > line_box[0] and line_box[3] > line_box[1]:
                        line_boxes.append(line_box)
                except Exception:
                    pass
        if not lines:
            continue
        text = "\n".join(lines)
        avg_size = statistics.median(sizes) if sizes else body_size
        mono_ratio = (
            sum(1 for font in fonts if _MONO_RE.search(font)) / len(fonts) if fonts else 0.0
        )
        bold_ratio = (bold_chars / total_chars) if total_chars else 0.0
        italic_ratio = (italic_chars / total_chars) if total_chars else 0.0
        non_space = len(re.sub(r"\s+", "", text))
        bbox = tuple(float(v) for v in block.get("bbox", (0, 0, 0, 0)))
        color = 0
        if colors:
            color = max(set(colors), key=colors.count)
        items.append(
            {
                "kind": "text",
                "bbox": bbox,
                "y0": bbox[1],
                "x0": bbox[0],
                "lines": lines,
                "line_boxes": line_boxes,
                "text": text,
                "size": avg_size,
                "body_size": body_size,
                "mono": mono_ratio >= 0.8,
                "bold": bold_ratio >= 0.7,
                "italic": italic_ratio >= 0.7,
                "color": color,
                "rotation": max(set(rotations), key=rotations.count) if rotations else 0,
                "chars": non_space,
                "page": page_no,
            }
        )
    page_width = float("inf")
    try:
        page_width = float(page.rect.width)
    except Exception:
        pass
    for item in items:
        x0, _y0, x1, _y1 = item["bbox"]
        width = max(1.0, x1 - x0)
        center = (x0 + x1) / 2.0
        if page_width != float("inf"):
            if (
                width < page_width * 0.8
                and abs(center - page_width / 2.0) <= page_width * 0.04
            ):
                item["align"] = 1
            elif x0 > page_width * 0.5:
                item["align"] = 2
            else:
                item["align"] = 0
        else:
            item["align"] = 0
    # Determine heading font-size tiers so the document keeps a useful hierarchy.
    heading_sizes = sorted(
        {
            round(item["size"], 1)
            for item in items
            if not item["mono"]
            and item["chars"] <= 220
            and (
                item["size"] >= item["body_size"] * 1.12
                or (item["bold"] and item["chars"] <= 120 and len(item["lines"]) <= 2)
            )
        },
        reverse=True,
    )
    level_for_size = {size: min(4, index + 1) for index, size in enumerate(heading_sizes)}
    for item in items:
        if item["mono"]:
            item["kind"] = "code"
        elif item["chars"] <= 220 and not item["bold"] and _looks_like_heading_only_by_size(item):
            item["kind"] = "heading"
            item["level"] = level_for_size.get(round(item["size"], 1), 3)
        elif (
            item["chars"] <= 120
            and len(item["lines"]) <= 2
            and item["bold"]
            and (item["size"] >= item["body_size"] * 1.05 or item["chars"] <= 90)
            and not item["text"].rstrip().endswith((".", "!", "?", ";", ","))
        ):
            item["kind"] = "heading"
            item["level"] = level_for_size.get(round(item["size"], 1), 3)
        elif _BULLET_LINE_RE.match(item["lines"][0]) or _ORDERED_LINE_RE.match(item["lines"][0]):
            item["kind"] = "list"
        else:
            item["kind"] = "paragraph"
    return items


def _looks_like_heading_only_by_size(item: dict[str, Any]) -> bool:
    return item["size"] >= item["body_size"] * 1.12 and item["chars"] <= 220


def _overlap_ratio(inner: tuple[float, float, float, float], outer: tuple[float, float, float, float]) -> float:
    x0 = max(inner[0], outer[0])
    y0 = max(inner[1], outer[1])
    x1 = min(inner[2], outer[2])
    y1 = min(inner[3], outer[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    area = max(1.0, (inner[2] - inner[0]) * (inner[3] - inner[1]))
    return ((x1 - x0) * (y1 - y0)) / area


def _page_blocks(page: Any, page_no: int) -> list[Block]:
    items = _extract_text_items(page, page_no)
    table_items = _extract_tables(page)
    out: list[Block] = []
    # Drop text blocks that mostly sit inside a detected table.
    kept_items: list[dict[str, Any]] = []
    for item in items:
        if any(_overlap_ratio(item["bbox"], table["bbox"]) > 0.35 for table in table_items):
            continue
        kept_items.append(item)
    combined: list[dict[str, Any]] = kept_items + [
        {
            "kind": "table",
            "bbox": table["bbox"],
            "y0": table["bbox"][1],
            "x0": table["bbox"][0],
            "rows": table["rows"],
            "header_rows": table["header_rows"],
            "cell_bboxes": table.get("cell_bboxes") or [],
        }
        for table in table_items
    ]
    combined.sort(key=lambda entry: (round(entry["y0"], 1), round(entry["x0"], 1)))
    for entry in combined:
        kind = entry["kind"]
        if kind == "table":
            out.append(
                Block(
                    id="",
                    type="table",
                    rows=entry["rows"],
                    translatable=True,
                    attrs={
                        "page": page_no,
                        "bbox": entry["bbox"],
                        "header_rows": entry["header_rows"],
                        "source": "pdf_table",
                        "cell_bboxes": entry.get("cell_bboxes") or [],
                    },
                )
            )
            continue
        lines = entry["lines"]
        text = _join_lines(lines)
        if not text:
            continue
        attrs: dict[str, Any] = {
            "page": page_no,
            "bbox": entry["bbox"],
            "size": float(entry.get("size", 11.0) or 11.0),
            "color": int(entry.get("color", 0) or 0),
            "bold": bool(entry.get("bold")),
            "italic": bool(entry.get("italic")),
            "rotation": int(entry.get("rotation", 0) or 0),
            "align": int(entry.get("align", 0) or 0),
        }
        line_boxes = list(entry.get("line_boxes") or [])
        if line_boxes:
            attrs["line_boxes"] = line_boxes
        if kind == "heading":
            out.append(
                Block(
                    id="",
                    type="heading",
                    text=re.sub(r"\s+", " ", text).strip(),
                    level=int(entry.get("level", 2)),
                    translatable=True,
                    attrs=attrs,
                )
            )
        elif kind == "code":
            code_lines = [line.rstrip() for line in lines]
            while code_lines and not code_lines[0].strip():
                code_lines.pop(0)
            while code_lines and not code_lines[-1].strip():
                code_lines.pop()
            out.append(Block(id="", type="code", text="\n".join(code_lines), translatable=False, attrs=attrs))
        elif kind == "list":
            list_blocks, remainder, remainder_boxes = _list_blocks_from_lines(
                lines,
                page=page_no,
                line_boxes=line_boxes,
                base_attrs=attrs,
            )
            out.extend(list_blocks)
            remainder_text = _join_lines(remainder)
            if remainder_text:
                remainder_attrs = dict(attrs)
                remainder_bbox = _union_boxes(remainder_boxes)
                if remainder_bbox:
                    remainder_attrs["bbox"] = remainder_bbox
                out.append(
                    Block(
                        id="",
                        type="paragraph",
                        text=remainder_text,
                        translatable=True,
                        attrs=remainder_attrs,
                    )
                )
        else:
            out.append(Block(id="", type="paragraph", text=text, translatable=True, attrs=attrs))
    return out


def _pixmap_to_rgb_array(pixmap: Any) -> Any:
    """Convert a PyMuPDF RGB pixmap directly to a numpy array without PNG encode/decode."""
    import numpy as np

    return (
        np.frombuffer(pixmap.samples, dtype=np.uint8)
        .reshape(pixmap.height, pixmap.width, pixmap.n)
        .copy()
    )


def _pixmap_to_pil(pixmap: Any) -> Any:
    """Convert a PyMuPDF RGB pixmap directly to a PIL Image without PNG encode/decode."""
    from PIL import Image

    mode = "RGB" if pixmap.n == 3 else "L" if pixmap.n == 1 else "RGBA"
    return Image.frombytes(mode, (pixmap.width, pixmap.height), pixmap.samples)


def _ocr_paragraphs_to_blocks(
    page_no: int,
    paragraphs: list[str],
    error: Exception | None,
    warnings: list[str],
) -> list[Block]:
    if error is not None:
        if isinstance(error, OCRUnavailableError):
            warnings.append(
                f"Page {page_no} appears to be scanned, but OCR is unavailable: {error}"
            )
        else:
            warnings.append(f"OCR could not be completed for page {page_no}: {error}")
        return []
    cleaned = [p for p in paragraphs if p and p.strip()]
    if not cleaned:
        warnings.append(f"No text could be recognized on scanned page {page_no}.")
        return []
    warnings.append(
        f"Page {page_no} was scanned; its text was extracted with OCR and may contain recognition errors."
    )
    return [
        Block(
            id="",
            type="paragraph",
            text=re.sub(r"[ \t]+", " ", paragraph).strip(),
            translatable=True,
            attrs={"page": page_no, "ocr": True},
        )
        for paragraph in cleaned
    ]


def _ocr_page(page: Any, page_no: int, warnings: list[str]) -> list[Block]:
    try:
        images = page.get_images(full=True)
    except Exception:
        images = []
    if not images:
        warnings.append(f"Page {page_no} has no extractable text.")
        return []
    try:
        pixmap = page.get_pixmap(dpi=_pdf_ocr_dpi(), alpha=False)
        image = _pixmap_to_pil(pixmap) if ocr_image_paragraphs is not _DEFAULT_OCR_IMAGE_PARAGRAPHS else _pixmap_to_rgb_array(pixmap)
        paragraphs = ocr_image_paragraphs(image)
        return _ocr_paragraphs_to_blocks(page_no, paragraphs, None, warnings)
    except Exception as exc:
        return _ocr_paragraphs_to_blocks(page_no, [], exc, warnings)


@register_parser("pdf")
def parse_pdf(data: bytes, filename: str | None) -> RawParse:
    try:
        import pymupdf as fitz
    except Exception as exc:  # pragma: no cover
        raise ParserError("PDF parsing requires the PyMuPDF package.") from exc
    try:
        document = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ParserError(
            "Could not open the PDF. It may be corrupt or not a valid PDF file. " f"Details: {exc}"
        ) from exc
    try:
        if getattr(document, "needs_pass", False):
            raise ParserError("This PDF is password-protected. Remove the password and try again.")
        page_count = int(document.page_count)
        if page_count == 0:
            raise ParserError("The PDF has no pages.")

        report_parse_progress(
            stage="reading",
            percent=5,
            current_page=0,
            total_pages=page_count,
            detail=f"Inspecting {page_count} PDF page{'s' if page_count != 1 else ''}…",
        )

        # Pass 1: inspect pages, extract native text immediately, and render scanned pages for OCR.
        page_blocks_map: dict[int, list[Block]] = {}
        page_warnings_map: dict[int, list[str]] = {}
        ocr_queue: list[tuple[int, Any]] = []
        ocr_fallback_text: dict[int, tuple[str, Any]] = {}
        dpi = _pdf_ocr_dpi()
        use_custom_ocr = ocr_image_paragraphs is not _DEFAULT_OCR_IMAGE_PARAGRAPHS

        for index in range(page_count):
            if is_parse_cancelled():
                raise ParseCancelledError("Document parsing was cancelled.")
            page_no = index + 1
            page_warnings: list[str] = []
            page_warnings_map[page_no] = page_warnings
            try:
                page = document.load_page(index)
                raw_text = page.get_text("text") or ""
            except Exception as exc:
                page_warnings.append(f"Page {page_no} could not be read: {exc}")
                continue

            compact = re.sub(r"\s+", "", raw_text)
            if len(compact) < 15:
                try:
                    has_images = bool(page.get_images(full=True))
                except Exception:
                    has_images = False
                if has_images:
                    try:
                        pixmap = page.get_pixmap(dpi=dpi, alpha=False)
                        img = _pixmap_to_pil(pixmap) if use_custom_ocr else _pixmap_to_rgb_array(pixmap)
                        ocr_queue.append((page_no, img))
                        if raw_text.strip():
                            ocr_fallback_text[page_no] = (raw_text, page)
                    except Exception as exc:
                        page_warnings.append(f"OCR could not be completed for page {page_no}: {exc}")
                elif not raw_text.strip():
                    page_warnings.append(f"Page {page_no} has no extractable text.")
                elif raw_text.strip():
                    try:
                        page_blocks_map[page_no] = _page_blocks(page, page_no)
                    except Exception as exc:
                        page_warnings.append(f"Page {page_no} could not be read: {exc}")
            else:
                try:
                    page_blocks_map[page_no] = _page_blocks(page, page_no)
                except Exception as exc:
                    page_warnings.append(f"Page {page_no} could not be fully parsed: {exc}")

            inspect_pct = 5 + round(10 * page_no / page_count)
            report_parse_progress(
                stage="reading",
                percent=inspect_pct,
                current_page=page_no,
                total_pages=page_count,
                detail=f"Inspecting page {page_no} of {page_count}…",
            )

        # Pass 2: run OCR in parallel across scanned pages with per-page progress callbacks.
        ocr_pages: list[int] = []
        ocr_total = len(ocr_queue)
        if ocr_total > 0:
            report_parse_progress(
                stage="ocr",
                percent=15,
                current_page=0,
                total_pages=page_count,
                ocr_completed=0,
                ocr_total=ocr_total,
                detail=f"Running OCR on {ocr_total} scanned page{'s' if ocr_total != 1 else ''}…",
            )

            def _on_ocr_page_done(_page_no: int, completed: int, total: int) -> None:
                pct = 15 + round(80 * completed / max(1, total))
                report_parse_progress(
                    stage="ocr",
                    percent=pct,
                    current_page=completed,
                    total_pages=page_count,
                    ocr_completed=completed,
                    ocr_total=total,
                    detail=f"OCR completed for {completed} of {total} scanned page{'s' if total != 1 else ''}…",
                )

            if use_custom_ocr:
                ocr_results: dict[int, tuple[list[str], Exception | None]] = {}
                for done_idx, (page_no, img) in enumerate(ocr_queue, start=1):
                    if is_parse_cancelled():
                        raise ParseCancelledError("Document parsing was cancelled.")
                    try:
                        ocr_results[page_no] = (ocr_image_paragraphs(img), None)
                    except Exception as exc:
                        ocr_results[page_no] = ([], exc)
                    _on_ocr_page_done(page_no, done_idx, ocr_total)
            else:
                ocr_results = ocr_images_paragraphs_parallel(
                    ocr_queue,
                    on_page_done=_on_ocr_page_done,
                    cancel_event=current_parse_cancel_event(),
                )

            for page_no, _img in ocr_queue:
                paragraphs, err = ocr_results.get(page_no, ([], None))
                page_warnings = page_warnings_map[page_no]
                ocr_blocks = _ocr_paragraphs_to_blocks(page_no, paragraphs, err, page_warnings)
                if ocr_blocks:
                    page_blocks_map[page_no] = ocr_blocks
                    ocr_pages.append(page_no)
                elif page_no in ocr_fallback_text:
                    _, fallback_page = ocr_fallback_text[page_no]
                    try:
                        page_blocks_map[page_no] = _page_blocks(fallback_page, page_no)
                    except Exception as exc:
                        page_warnings.append(f"Page {page_no} could not be read: {exc}")
        else:
            report_parse_progress(
                stage="reading",
                percent=92,
                current_page=page_count,
                total_pages=page_count,
                detail=f"Extracted text from {page_count} page{'s' if page_count != 1 else ''}…",
            )

        # Assemble in deterministic page order.
        blocks: list[Block] = []
        warnings: list[str] = []
        for page_no in range(1, page_count + 1):
            blocks.extend(page_blocks_map.get(page_no, []))
            warnings.extend(page_warnings_map.get(page_no, []))

        if not blocks:
            details = " ".join(warning for warning in warnings[:4] if warning)
            message = "No readable text could be extracted from this PDF."
            if details:
                message += " " + details
            raise ParserError(message)
        return RawParse(
            blocks=blocks,
            warnings=warnings,
            page_count=page_count,
            source_data={"page_count": page_count, "ocr_pages": sorted(ocr_pages)},
        )
    finally:
        try:
            document.close()
        except Exception:
            pass
