"""EPUB and RTF parsers."""

from __future__ import annotations

import io

from lxml import etree

from app.models import Block
from app.parsers.base import ParserError, RawParse, register_parser
from app.parsers.html_docs import html_to_raw
from app.parsers.text import blocks_from_lines
from app.parsers.utils import clean_text, decode_bytes, detect_markup_charset


@register_parser("epub")
def parse_epub(data: bytes, filename: str | None) -> RawParse:
    try:
        from ebooklib import ITEM_DOCUMENT, ITEM_NAVIGATION, epub
    except Exception as exc:  # pragma: no cover
        raise ParserError("EPUB parsing requires the EbookLib package.") from exc
    try:
        book = epub.read_epub(io.BytesIO(data))
    except Exception as exc:
        raise ParserError(
            "Could not read the EPUB file. It may be corrupt, encrypted with DRM, or not a valid EPUB. "
            f"Details: {exc}"
        ) from exc

    title = None
    try:
        titles = book.get_metadata("DC", "title")
        if titles and titles[0] and titles[0][0]:
            title = str(titles[0][0]).strip() or None
    except Exception:
        pass

    ordered_items = []
    seen_ids: set[str] = set()
    for entry in book.spine:
        if isinstance(entry, (tuple, list)):
            idref = entry[0] if entry else None
        else:
            idref = entry
        if not idref:
            continue
        try:
            item = book.get_item_with_id(idref)
        except Exception:
            item = None
        if item is None:
            continue
        try:
            if item.get_type() in (ITEM_NAVIGATION,):
                continue
            if "nav" in (item.get_properties() or []):
                continue
        except Exception:
            pass
        if item.get_id() in seen_ids:
            continue
        seen_ids.add(item.get_id())
        ordered_items.append(item)
    if not ordered_items:
        # Some malformed EPUBs have an empty or broken spine; fall back to document order.
        try:
            for item in book.get_items_of_type(ITEM_DOCUMENT):
                if "nav" in (item.get_properties() or []):
                    continue
                ordered_items.append(item)
        except Exception:
            pass

    blocks: list[Block] = []
    warnings: list[str] = []
    for chapter_index, item in enumerate(ordered_items, start=1):
        try:
            content = item.get_content()
            if not content:
                continue
            html, _encoding = decode_bytes(content, preferred=detect_markup_charset(content))
            raw = html_to_raw(html)
        except Exception as exc:
            warnings.append(f"Chapter {chapter_index} could not be parsed: {exc}")
            continue
        try:
            item_name = item.get_name()
        except Exception:
            item_name = ""
        for block in raw.blocks:
            block.attrs = {**(block.attrs or {}), "epub_item": item_name}
        blocks.extend(raw.blocks)
        for warning in raw.warnings:
            # Avoid drowning the user in per-chapter image notices.
            if "image(s)" in warning:
                warnings.append(f"Chapter {chapter_index}: {warning}")
            elif "No readable text" in warning:
                continue
            else:
                warnings.append(f"Chapter {chapter_index}: {warning}")
    # NCX navigation labels are metadata rather than spine content, so they are
    # appended explicitly and translated alongside the navigation document.
    try:
        ncx_items = list(book.get_items_of_type(ITEM_NAVIGATION))
    except Exception:
        ncx_items = []
    for item in ncx_items:
        try:
            content = item.get_content()
            if not content:
                continue
            root = etree.fromstring(content)
        except Exception as exc:
            warnings.append(f"The NCX navigation file could not be parsed: {exc}")
            continue
        try:
            item_name = item.get_name()
        except Exception:
            item_name = ""
        ncx_index = 0
        for element in root.iter():
            local = element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""
            if local != "text":
                continue
            parent = element.getparent()
            parent_local = parent.tag.rsplit("}", 1)[-1] if parent is not None and isinstance(parent.tag, str) else ""
            if parent_local != "navLabel":
                continue
            text = (element.text or "").strip()
            if not text:
                continue
            blocks.append(
                Block(
                    id="",
                    type="paragraph",
                    text=text,
                    translatable=True,
                    attrs={"epub_item": item_name, "epub_ncx_index": ncx_index},
                )
            )
            ncx_index += 1
    if not blocks:
        warnings.append("No readable text was found in the EPUB file.")
    return RawParse(blocks=blocks, title=title, warnings=warnings)


@register_parser("rtf")
def parse_rtf(data: bytes, filename: str | None) -> RawParse:
    try:
        from striprtf.striprtf import rtf_to_text
    except Exception as exc:  # pragma: no cover
        raise ParserError("RTF parsing requires the striprtf package.") from exc
    raw_text, _encoding = decode_bytes(data, preferred="latin-1")
    try:
        text = rtf_to_text(raw_text, errors="ignore")
    except Exception as exc:
        raise ParserError(f"Could not parse the RTF file: {exc}") from exc
    text = clean_text(text)
    blocks = blocks_from_lines(text, single_newline_paragraphs=True)
    warnings: list[str] = []
    if not blocks:
        warnings.append("No readable text was found in the RTF file.")
    else:
        warnings.append(
            "RTF was converted to paragraphs and list items; advanced RTF formatting such as "
            "tables, text boxes, or tracked changes is not preserved."
        )
    return RawParse(blocks=blocks, warnings=warnings, encoding="rtf")
