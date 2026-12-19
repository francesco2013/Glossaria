"""HTML document parsing with structure extraction (headings, lists, tables, code)."""

from __future__ import annotations

import re
from typing import Any

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from app.models import Block
from app.parsers.base import RawParse, register_parser
from app.parsers.utils import clean_text, decode_bytes, detect_markup_charset

_SKIP_TAGS = {
    "script",
    "style",
    "noscript",
    "template",
    "svg",
    "canvas",
    "head",
    "meta",
    "link",
    "base",
    "source",
    "track",
    "param",
    "object",
    "embed",
    "iframe",
    "audio",
    "video",
    "map",
}
_INLINE_TAGS = {
    "a",
    "abbr",
    "b",
    "bdi",
    "bdo",
    "br",
    "cite",
    "code",
    "data",
    "del",
    "dfn",
    "em",
    "i",
    "ins",
    "kbd",
    "label",
    "mark",
    "q",
    "rp",
    "rt",
    "ruby",
    "s",
    "samp",
    "small",
    "span",
    "strong",
    "sub",
    "sup",
    "time",
    "u",
    "var",
    "wbr",
}
_HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
_SKIP_CHILD_TAGS = {"script", "style", "noscript", "template"}


def _normalize_ws(text: str, *, keep_newlines: bool = False) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    if not keep_newlines:
        return re.sub(r"\s+", " ", text).strip()
    lines = [re.sub(r"[ \t\f\v]+", " ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line).strip()


def _text_of(element: Tag | NavigableString, *, keep_breaks: bool = True) -> str:
    """Extract visible text, honoring <br> as a line break and skipping scripts."""
    if isinstance(element, NavigableString):
        return str(element)
    parts: list[str] = []

    def visit(node: Any) -> None:
        if isinstance(node, Comment):
            return
        if isinstance(node, NavigableString):
            parts.append(str(node))
            return
        if not isinstance(node, Tag):
            return
        name = node.name.lower() if node.name else ""
        if name in _SKIP_CHILD_TAGS:
            return
        if name == "br":
            parts.append("\n" if keep_breaks else " ")
            return
        if name == "img":
            alt = node.get("alt")
            if alt:
                parts.append(" " + str(alt) + " ")
            return
        for child in node.children:
            visit(child)

    for child in element.children:
        visit(child)
    return _normalize_ws("".join(parts), keep_newlines=keep_breaks)


def _cell_text(cell: Tag) -> str:
    value = _text_of(cell, keep_breaks=False)
    return re.sub(r"\s+", " ", value).strip()


def _block(
    block_type: str,
    text: str = "",
    *,
    level: int | None = None,
    translate: bool = True,
    rows: list[list[str]] | None = None,
    source: Tag | None = None,
    **kwargs: Any,
) -> Block:
    attrs = dict(kwargs.pop("attrs", None) or {})
    if source is not None:
        attrs["html_path"] = _tag_path(source)
    return Block(
        id="",
        type=block_type,  # type: ignore[arg-type]
        text=text,
        level=level,
        rows=rows,
        translatable=translate,
        attrs=attrs,
        **kwargs,
    )


def _tag_path(tag: Tag) -> list[int]:
    parts: list[int] = []
    current: Any = tag
    while isinstance(current, Tag) and current.name:
        parent = current.parent
        if parent is None or not isinstance(parent, Tag) and not isinstance(parent, BeautifulSoup):
            break
        siblings = [child for child in parent.children if isinstance(child, Tag)]
        try:
            index = siblings.index(current)
        except ValueError:
            break
        parts.append(index)
        current = parent
    return list(reversed(parts))


def _handle_table(table: Tag, out: list[Block]) -> None:
    caption = table.find("caption", recursive=False)
    if caption is not None:
        cap_text = _text_of(caption, keep_breaks=False)
        if cap_text:
            out.append(_block("caption", cap_text, source=caption))
    rows: list[list[str]] = []
    header_flags: list[bool] = []
    for tr in table.find_all("tr"):
        if tr.find_parent("table") is not table:
            continue
        cells = [c for c in tr.children if isinstance(c, Tag) and c.name in ("th", "td")]
        if not cells:
            continue
        row = [_cell_text(cell) for cell in cells]
        rows.append(row)
        header_flags.append(all(cell.name == "th" for cell in cells))
    if not rows:
        return
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    header_rows = 0
    for is_header in header_flags:
        if is_header:
            header_rows += 1
        else:
            break
    out.append(_block("table", rows=rows, attrs={"header_rows": header_rows}, source=table))


def _handle_code(pre: Tag, out: list[Block]) -> None:
    code = pre.find("code")
    text = clean_text(_text_of(pre, keep_breaks=True))
    if not text:
        return
    attrs: dict[str, Any] = {}
    if code is not None:
        classes = code.get("class") or []
        if isinstance(classes, str):
            classes = classes.split()
        for cls in classes:
            match = re.match(r"(?:language|lang)-(.+)", cls)
            if match:
                attrs["language"] = match.group(1)
                break
        if "data-lang" in code.attrs:
            attrs["language"] = str(code.attrs["data-lang"])
    out.append(_block("code", text, translate=False, attrs=attrs, source=pre))


def _handle_block_element(tag: Tag, ctx: dict[str, Any], out: list[Block], state: dict[str, int]) -> None:
    name = tag.name.lower() if tag.name else ""
    if name in _SKIP_TAGS:
        return
    if name in _HEADING_TAGS:
        text = _text_of(tag, keep_breaks=False)
        if text:
            out.append(_block("heading", text, level=int(name[1]), source=tag))
        return
    if name == "p":
        text = _text_of(tag, keep_breaks=True)
        if not text:
            return
        if ctx.get("caption"):
            out.append(_block("caption", text, source=tag))
        elif ctx.get("li"):
            out.append(
                _block(
                    "list_item",
                    text,
                    level=int(ctx.get("list_level", 1)),
                    ordered=bool(ctx.get("list_ordered")),
                    source=tag,
                )
            )
        elif ctx.get("quote"):
            out.append(_block("quote", text, source=tag))
        else:
            out.append(_block("paragraph", text, source=tag))
        return
    if name in ("ul", "ol"):
        _handle_list(tag, ordered=(name == "ol"), level=int(ctx.get("list_level", 0)) + 1, ctx=ctx, out=out, state=state)
        return
    if name == "li":
        _handle_list_item(tag, ordered=bool(ctx.get("list_ordered")), level=int(ctx.get("list_level", 0)) + 1, ctx=ctx, out=out, state=state)
        return
    if name == "table":
        _handle_table(tag, out)
        return
    if name == "pre":
        _handle_code(tag, out)
        return
    if name == "blockquote":
        _walk(tag, {**ctx, "quote": True, "caption": False}, out, state)
        return
    if name == "figcaption":
        text = _text_of(tag, keep_breaks=False)
        if text:
            out.append(_block("caption", text, source=tag))
        return
    if name == "figure":
        _walk(tag, {**ctx, "caption": False}, out, state)
        return
    if name in ("dt",):
        text = _text_of(tag, keep_breaks=False)
        if text:
            out.append(_block("key_value", text, key_path=None, attrs={"definition_term": True}, source=tag))
        return
    if name in ("dd", "summary", "address", "legend"):
        text = _text_of(tag, keep_breaks=True)
        if text:
            out.append(_block("paragraph", text, source=tag))
        return
    if name == "img":
        alt = tag.get("alt")
        if alt and str(alt).strip():
            out.append(_block("caption", str(alt).strip(), attrs={"image_alt": True}, source=tag))
        return
    if name == "hr":
        return
    if name in _SKIP_TAGS:
        return
    # Generic containers: recurse so their mixed inline and block children are handled.
    _walk(tag, {**ctx, "caption": False}, out, state)


def _handle_list(tag: Tag, *, ordered: bool, level: int, ctx: dict[str, Any], out: list[Block], state: dict[str, int]) -> None:
    for child in tag.children:
        if isinstance(child, Tag) and child.name == "li":
            _handle_list_item(child, ordered=ordered, level=level, ctx=ctx, out=out, state=state)


def _handle_list_item(li: Tag, *, ordered: bool, level: int, ctx: dict[str, Any], out: list[Block], state: dict[str, int]) -> None:
    inline_buffer: list[str] = []
    item_ctx = {
        **ctx,
        "li": True,
        "list_ordered": ordered,
        "list_level": level,
        "caption": False,
        "quote": False,
    }

    def emit_gathered() -> None:
        text = _normalize_ws("".join(inline_buffer), keep_newlines=True)
        inline_buffer.clear()
        if text:
            out.append(_block("list_item", text, level=level, ordered=ordered, source=li))

    for child in li.children:
        if isinstance(child, Comment):
            continue
        if isinstance(child, NavigableString):
            inline_buffer.append(str(child))
            continue
        if not isinstance(child, Tag):
            continue
        name = child.name.lower() if child.name else ""
        if name in _SKIP_CHILD_TAGS:
            continue
        if name in _INLINE_TAGS:
            if name == "br":
                inline_buffer.append("\n")
            elif name == "img":
                alt = child.get("alt")
                if alt:
                    inline_buffer.append(" " + str(alt) + " ")
            else:
                inline_buffer.append(_text_of(child, keep_breaks=True))
            continue
        if name in ("ul", "ol"):
            emit_gathered()
            _handle_list(child, ordered=(name == "ol"), level=level + 1, ctx=item_ctx, out=out, state=state)
            continue
        if name == "p":
            emit_gathered()
            _handle_block_element(child, item_ctx, out, state)
            continue
        emit_gathered()
        _handle_block_element(child, item_ctx, out, state)
    emit_gathered()


def _walk(container: Tag, ctx: dict[str, Any], out: list[Block], state: dict[str, int]) -> None:
    inline_buffer: list[str] = []

    def flush_inline() -> None:
        text = _normalize_ws("".join(inline_buffer), keep_newlines=True)
        inline_buffer.clear()
        if not text:
            return
        if ctx.get("caption"):
            out.append(_block("caption", text, source=container))
        elif ctx.get("li"):
            out.append(
                _block(
                    "list_item",
                    text,
                    level=int(ctx.get("list_level", 1)),
                    ordered=bool(ctx.get("list_ordered")),
                    source=container,
                )
            )
        elif ctx.get("quote"):
            out.append(_block("quote", text, source=container))
        else:
            out.append(_block("paragraph", text, source=container))

    for child in container.children:
        if isinstance(child, Comment):
            continue
        if isinstance(child, NavigableString):
            inline_buffer.append(str(child))
            continue
        if not isinstance(child, Tag):
            continue
        name = child.name.lower() if child.name else ""
        if name in _SKIP_CHILD_TAGS:
            continue
        if name in ("img", "iframe", "video", "audio", "object", "embed", "canvas"):
            if name == "img":
                state["images"] += 1
                alt = child.get("alt")
                if alt:
                    flush_inline()
                    out.append(
                        _block(
                            "caption",
                            str(alt).strip(),
                            attrs={"image_alt": True},
                            source=child,
                        )
                    )
            elif name in ("iframe", "video", "audio", "object", "embed", "canvas"):
                state["embeds"] += 1
            continue
        if name in _INLINE_TAGS:
            if name == "br":
                inline_buffer.append("\n")
            else:
                inline_buffer.append(_text_of(child, keep_breaks=True))
            continue
        flush_inline()
        _handle_block_element(child, ctx, out, state)
    flush_inline()


def _clean_soup(soup: BeautifulSoup) -> None:
    for tag in soup.find_all(["script", "style", "noscript", "template"]):
        tag.decompose()
    for comment in soup.find_all(string=lambda value: isinstance(value, Comment)):
        comment.extract()


def html_to_raw(html: str, *, title: str | None = None, from_epub: bool = False) -> RawParse:
    soup = BeautifulSoup(html, "lxml")
    document_title = None
    title_tag = soup.find("title")
    if title_tag is not None:
        document_title = title_tag.get_text(" ", strip=True) or None
    body = soup.body or soup
    state = {"images": 0, "embeds": 0}
    blocks: list[Block] = []
    # The <title> element lives in <head>; walk only the body.
    _walk(body, {}, blocks, state)
    warnings: list[str] = []
    if state["images"]:
        warnings.append(
            f"{state['images']} image(s) in the HTML were not OCR-extracted; only text content was parsed."
        )
    if state["embeds"]:
        warnings.append(f"{state['embeds']} embedded media element(s) were not extracted from the HTML.")
    if not blocks:
        warnings.append("No readable text was found in the HTML document.")
    return RawParse(blocks=blocks, title=title or document_title, warnings=warnings)


def html_fragment_to_blocks(html: str) -> list[Block]:
    soup = BeautifulSoup(html, "html.parser")
    _clean_soup(soup)
    state = {"images": 0, "embeds": 0}
    out: list[Block] = []
    _walk(soup, {}, out, state)
    return out


@register_parser("html")
def parse_html(data: bytes, filename: str | None) -> RawParse:
    text, encoding = decode_bytes(data, preferred=detect_markup_charset(data))
    raw = html_to_raw(text)
    raw.encoding = encoding
    return raw
