"""In-place HTML/EPUB XHTML and NCX exporters."""

from __future__ import annotations

import re
from typing import Iterable

from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from lxml import etree

from app.exporters.archive import open_archive, rebuild_archive
from app.exporters.base import ExportContext, ExporterError
from app.exporters.helpers import distribute_text
from app.models import OutputBlock
from app.parsers.utils import decode_bytes, detect_markup_charset

_BLOCK_TAGS = {
    "ul",
    "ol",
    "table",
    "pre",
    "blockquote",
    "div",
    "p",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "section",
    "article",
}
_XML_DECL_RE = re.compile(r"^\ufeff?\s*(<\?xml[^>]*\?>)", re.IGNORECASE)


def _decode_and_parse(data: bytes) -> tuple[BeautifulSoup, str, str]:
    text, encoding = decode_bytes(
        data,
        preferred=detect_markup_charset(data),
    )
    xml_prefix = ""
    match = _XML_DECL_RE.match(text)
    if match:
        xml_prefix = match.group(1)
        text = text[match.end() :]
    return BeautifulSoup(text, "lxml"), encoding, xml_prefix


def _resolve_path(soup: BeautifulSoup, path: Iterable[int]) -> Tag | None:
    node: object = soup
    for index in path:
        children = [child for child in node.children if isinstance(child, Tag)]
        if not isinstance(index, int) or not (0 <= index < len(children)):
            return None
        node = children[index]
    return node if isinstance(node, Tag) else None


def _text_nodes(element: Tag, skip_tags: set[str]) -> list[NavigableString]:
    nodes: list[NavigableString] = []

    def visit(node: Tag) -> None:
        for child in node.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                nodes.append(child)
            elif isinstance(child, Tag):
                name = (child.name or "").lower()
                if name in ("script", "style", "noscript", "template") or name in skip_tags:
                    continue
                visit(child)

    visit(element)
    return nodes


def _replace_element_text(element: Tag, translated: str, *, skip_tags: set[str] | None = None) -> None:
    nodes = _text_nodes(element, skip_tags or set())
    if not nodes:
        return
    segments = [str(node) for node in nodes]
    chunks = distribute_text(segments, translated or "")
    for node, chunk in zip(nodes, chunks):
        node.replace_with(chunk)


def _has_block_children(element: Tag) -> bool:
    return any(
        isinstance(child, Tag) and (child.name or "").lower() in _BLOCK_TAGS
        for child in element.children
    )


def _replace_table(table: Tag, rows: list[list[str]]) -> None:
    found_rows = []
    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not table:
            continue
        cells = [cell for cell in tr.children if isinstance(cell, Tag) and cell.name in ("th", "td")]
        if cells:
            found_rows.append(cells)
    for cells, values in zip(found_rows, rows):
        for cell, value in zip(cells, values):
            _replace_element_text(cell, str(value), skip_tags={"table"})


def apply_html_blocks(soup: BeautifulSoup, blocks: list[OutputBlock]) -> int:
    missing = 0
    for block in blocks:
        if block.status != "done":
            continue
        path = block.attrs.get("html_path")
        if not isinstance(path, list):
            if block.translatable:
                missing += 1
            continue
        element = _resolve_path(soup, path)
        if element is None:
            if block.translatable:
                missing += 1
            continue
        if block.attrs.get("image_alt") and element.name == "img":
            element["alt"] = block.text or ""
            continue
        if block.type == "table":
            _replace_table(element, block.rows or [])
            continue
        skip_tags = None
        if block.type == "list_item" or _has_block_children(element):
            skip_tags = _BLOCK_TAGS
        _replace_element_text(element, block.text or "", skip_tags=skip_tags)
    return missing


def _encode_text(text: str, encoding: str) -> bytes:
    try:
        return text.encode(encoding or "utf-8")
    except Exception:
        return text.encode("utf-8")


def export_html_inplace(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is None:
        raise ExporterError("The original HTML source is not available.")
    if not any(block.status == "done" for block in ctx.blocks):
        return ctx.source_bytes
    soup, encoding, xml_prefix = _decode_and_parse(ctx.source_bytes)
    missing = apply_html_blocks(soup, ctx.blocks)
    if missing:
        raise ExporterError("This HTML does not contain source locations for all translated blocks.")
    rendered = (xml_prefix + "\n" if xml_prefix else "") + str(soup)
    return _encode_text(rendered, encoding)


def _member_name(names: list[str], item_name: str) -> str | None:
    if not item_name:
        return None
    if item_name in names:
        return item_name
    suffix = "/" + item_name
    matches = [name for name in names if name.endswith(suffix)]
    return matches[0] if len(matches) == 1 else None


def export_epub_inplace(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is None:
        raise ExporterError("The original EPUB source is not available.")
    if ctx.document.format != "epub":
        raise ExporterError("The original source is not an EPUB book.")
    by_item: dict[str, list[OutputBlock]] = {}
    for block in ctx.blocks:
        if block.status != "done":
            continue
        item_name = block.attrs.get("epub_item")
        if isinstance(item_name, str) and item_name:
            by_item.setdefault(item_name, []).append(block)
    if not by_item:
        return ctx.source_bytes

    replacements: dict[str, bytes] = {}
    with open_archive(ctx.source_bytes) as archive:
        names = archive.namelist()
        for item_name, blocks in by_item.items():
            member = _member_name(names, item_name)
            if member is None:
                continue
            content = archive.read(member)
            if any("epub_ncx_index" in block.attrs for block in blocks):
                try:
                    root = etree.fromstring(content)
                except Exception as exc:
                    raise ExporterError(f"Could not update the EPUB NCX file: {exc}") from exc
                text_elements = []
                for element in root.iter():
                    local = element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""
                    if local != "text":
                        continue
                    parent = element.getparent()
                    parent_local = parent.tag.rsplit("}", 1)[-1] if parent is not None else ""
                    if parent_local == "navLabel":
                        text_elements.append(element)
                for block in blocks:
                    index = block.attrs.get("epub_ncx_index")
                    if isinstance(index, int) and 0 <= index < len(text_elements):
                        text_elements[index].text = block.text or ""
                replacements[member] = etree.tostring(
                    root,
                    xml_declaration=True,
                    encoding="UTF-8",
                )
                continue
            soup, encoding, xml_prefix = _decode_and_parse(content)
            missing = apply_html_blocks(soup, blocks)
            if missing:
                # Keep the original XHTML for blocks we cannot map instead of failing the whole book.
                pass
            rendered = (xml_prefix + "\n" if xml_prefix else "") + str(soup)
            replacements[member] = _encode_text(rendered, encoding)
    if not replacements:
        return ctx.source_bytes
    with open_archive(ctx.source_bytes) as archive:
        first_stored = ("mimetype",) if "mimetype" in archive.namelist() else ()
    return rebuild_archive(ctx.source_bytes, replacements, first_stored=first_stored)
