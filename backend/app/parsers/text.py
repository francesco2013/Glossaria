"""Plain-text, Markdown, and pasted-text parsing."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from markdown_it import MarkdownIt
from markdown_it.token import Token

from app.models import Block
from app.parsers.base import RawParse, register_parser
from app.parsers.utils import clean_inline, clean_text, decode_bytes, marker_from_line


@dataclass
class _Node:
    type: str
    tag: str = ""
    token: Token | None = None
    children: list["_Node"] = field(default_factory=list)


_MD: MarkdownIt | None = None

_FRONT_MATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)\n(?:---|\.\.\.)[ \t]*(?:\n|\Z)", re.DOTALL)
_MD_SIGNAL_PATTERNS = [
    re.compile(r"^#{1,6}[ \t]+\S", re.MULTILINE),
    re.compile(r"^```", re.MULTILINE),
    re.compile(r"^~~~", re.MULTILINE),
    re.compile(r"^[ \t]*[-*+][ \t]+\S", re.MULTILINE),
    re.compile(r"^[ \t]*\d{1,9}[.)][ \t]+\S", re.MULTILINE),
    re.compile(r"^>[ \t]?\S", re.MULTILINE),
    re.compile(r"^[ \t]*\|?[ \t]*:?-{3,}:?[ \t]*\|", re.MULTILINE),
    re.compile(r"^[ \t]*={3,}[ \t]*$", re.MULTILINE),
]


def looks_like_markdown(text: str) -> bool:
    return any(pattern.search(text) for pattern in _MD_SIGNAL_PATTERNS)


def _get_md() -> MarkdownIt:
    global _MD
    if _MD is None:
        md = MarkdownIt("commonmark", {"html": True, "linkify": False, "typographer": False})
        md.enable(["table", "strikethrough"])
        _MD = md
    return _MD


def blocks_from_lines(text: str, *, single_newline_paragraphs: bool = False) -> list[Block]:
    """Turn text into paragraphs and list items, preserving line breaks in paragraphs."""
    blocks: list[Block] = []
    buffer: list[tuple[int, str]] = []

    def flush() -> None:
        if buffer:
            value = clean_text("\n".join(line for _, line in buffer))
            if value:
                blocks.append(
                    Block(
                        id="",
                        type="paragraph",
                        text=value,
                        translatable=True,
                        attrs={
                            "line_start": buffer[0][0],
                            "line_end": buffer[-1][0],
                        },
                    )
                )
            buffer.clear()

    for line_index, raw_line in enumerate(clean_text(text).split("\n")):
        line = raw_line.rstrip()
        if not line.strip():
            flush()
            continue
        marker = marker_from_line(line)
        if marker:
            flush()
            _kind, ordered, item_text, level = marker
            prefix = line[: len(line) - len(item_text)]
            blocks.append(
                Block(
                    id="",
                    type="list_item",
                    text=item_text,
                    ordered=(ordered == "true"),
                    level=level,
                    translatable=True,
                    attrs={
                        "line_start": line_index,
                        "line_end": line_index,
                        "list_prefix": prefix,
                    },
                )
            )
            continue
        if single_newline_paragraphs:
            flush()
            blocks.append(
                Block(
                    id="",
                    type="paragraph",
                    text=line.strip(),
                    translatable=True,
                    attrs={"line_start": line_index, "line_end": line_index},
                )
            )
        else:
            buffer.append((line_index, line))
    flush()
    return blocks


@register_parser("txt")
def parse_txt(data: bytes, filename: str | None) -> RawParse:
    text, encoding = decode_bytes(data)
    text = clean_text(text)
    blocks = blocks_from_lines(text)
    return RawParse(blocks=blocks, encoding=encoding)


def _build_tree(tokens: list[Token]) -> _Node:
    root = _Node("root")
    stack: list[_Node] = [root]
    for tok in tokens:
        if tok.nesting == 1:
            node_type = tok.type[:-5] if tok.type.endswith("_open") else tok.type
            node = _Node(node_type, tok.tag or "", tok)
            stack[-1].children.append(node)
            stack.append(node)
        elif tok.nesting == -1:
            if len(stack) > 1:
                stack.pop()
        else:
            stack[-1].children.append(_Node(tok.type, tok.tag or "", tok))
    return root


def _inline_text(token: Token | None) -> str:
    if token is None:
        return ""
    parts: list[str] = []
    children = token.children or []
    if children:
        for child in children:
            ctype = child.type
            if ctype in ("text", "code_inline", "emoji", "math_inline"):
                parts.append(child.content)
            elif ctype in ("softbreak", "hardbreak"):
                parts.append("\n" if ctype == "hardbreak" else " ")
            elif ctype == "image":
                alt = "".join(c.content for c in (child.children or []) if c.type == "text")
                parts.append(alt or child.content)
            elif ctype == "html_inline":
                parts.append(re.sub(r"<[^>]+>", "", child.content))
            # link_open/link_close, emphasis markers, etc. contribute no characters
    else:
        parts.append(token.content or "")
    return clean_text("".join(parts))


def _first_inline(node: _Node) -> Token | None:
    for child in node.children:
        if child.type == "inline":
            return child.token
    return None


def _cell_text(cell: _Node) -> str:
    token = _first_inline(cell)
    text = _inline_text(token)
    return re.sub(r"\s+", " ", text).strip()


def _table_rows(node: _Node) -> tuple[list[list[str]], int]:
    rows: list[list[str]] = []
    header_rows = 0

    def collect(section: _Node, is_header: bool) -> None:
        nonlocal header_rows
        found = 0
        for tr in section.children:
            if tr.type != "tr":
                continue
            row = [_cell_text(cell) for cell in tr.children if cell.type in ("th", "td")]
            if row:
                rows.append(row)
                found += 1
        if is_header:
            header_rows += found

    for child in node.children:
        if child.type == "thead":
            collect(child, True)
        elif child.type == "tbody":
            collect(child, False)
        elif child.type == "tr":
            row = [_cell_text(cell) for cell in child.children if cell.type in ("th", "td")]
            if row:
                rows.append(row)
    if rows:
        width = max(len(row) for row in rows)
        rows = [row + [""] * (width - len(row)) for row in rows]
    return rows, header_rows


def _markdown_line_attrs(node: _Node, line_offset: int) -> dict[str, int]:
    token = node.token
    mapping = getattr(token, "map", None) if token is not None else None
    if mapping and len(mapping) == 2:
        start = int(mapping[0])
        end = max(start, int(mapping[1]) - 1)
        return {"line_start": start + line_offset, "line_end": end + line_offset}
    return {}


def _walk(
    nodes: list[_Node],
    context: dict,
    out: list[Block],
    line_offset: int = 0,
) -> None:
    from app.parsers.html_docs import html_fragment_to_blocks

    for node in nodes:
        ntype = node.type
        line_attrs = _markdown_line_attrs(node, line_offset)
        if ntype == "heading":
            text = _inline_text(_first_inline(node))
            if not text:
                continue
            level = 1
            if node.tag and node.tag[0] == "h" and node.tag[1:].isdigit():
                level = max(1, min(6, int(node.tag[1:])))
            out.append(
                Block(
                    id="",
                    type="heading",
                    text=text,
                    level=level,
                    translatable=True,
                    attrs=line_attrs,
                )
            )
        elif ntype == "paragraph":
            text = _inline_text(_first_inline(node))
            if not text:
                continue
            if context.get("list_item"):
                out.append(
                    Block(
                        id="",
                        type="list_item",
                        text=text,
                        ordered=bool(context.get("list_ordered")),
                        level=int(context.get("list_level", 1)),
                        translatable=True,
                        attrs=line_attrs,
                    )
                )
            elif context.get("quote"):
                out.append(Block(id="", type="quote", text=text, translatable=True, attrs=line_attrs))
            else:
                out.append(Block(id="", type="paragraph", text=text, translatable=True, attrs=line_attrs))
        elif ntype in ("bullet_list", "ordered_list"):
            ordered = ntype == "ordered_list"
            new_context = {
                **context,
                "list_ordered": ordered,
                "list_level": int(context.get("list_level", 0)) + 1,
            }
            _walk(node.children, new_context, out, line_offset)
        elif ntype == "list_item":
            _walk(node.children, {**context, "list_item": True}, out, line_offset)
        elif ntype == "blockquote":
            _walk(node.children, {**context, "quote": True, "list_item": False}, out, line_offset)
        elif ntype in ("fence", "code_block"):
            token = node.token
            content = clean_text((token.content if token else "").rstrip("\n"))
            if not content:
                continue
            info = ""
            if ntype == "fence" and token is not None:
                info = (token.info or "").strip().split()[0] if (token.info or "").strip() else ""
            out.append(
                Block(
                    id="",
                    type="code",
                    text=content,
                    translatable=False,
                    attrs={**({"language": info} if info else {}), **line_attrs},
                )
            )
        elif ntype == "table":
            rows, header_rows = _table_rows(node)
            if rows:
                out.append(
                    Block(
                        id="",
                        type="table",
                        rows=rows,
                        translatable=True,
                        attrs={"header_rows": header_rows, **line_attrs},
                    )
                )
        elif ntype == "html_block":
            html = node.token.content if node.token is not None else ""
            if html and html.strip():
                out.extend(html_fragment_to_blocks(html))
        # hr, inline, and unknown tokens are structural and emit no content
        # (inline tokens are consumed by their parent heading/paragraph nodes).


def _markdown_blocks(text: str) -> tuple[list[Block], list[str]]:
    blocks: list[Block] = []
    warnings: list[str] = []
    match = _FRONT_MATTER_RE.match(text)
    line_offset = 0
    if match:
        front = clean_text(match.group(0))
        if front:
            blocks.append(
                Block(
                    id="",
                    type="code",
                    text=front,
                    translatable=False,
                    attrs={
                        "frontmatter": True,
                        "line_start": 0,
                        "line_end": max(0, text[: match.end()].count("\n") - 1),
                    },
                )
            )
        line_offset = text[: match.end()].count("\n")
        text = text[match.end() :]
    tokens = _get_md().parse(text)
    tree = _build_tree(tokens)
    _walk(tree.children, {}, blocks, line_offset)
    return blocks, warnings


@register_parser("md")
def parse_markdown(data: bytes, filename: str | None) -> RawParse:
    text, encoding = decode_bytes(data)
    text = clean_text(text)
    if not text:
        return RawParse(blocks=[], encoding=encoding, warnings=["The Markdown file is empty."])
    blocks, warnings = _markdown_blocks(text)
    return RawParse(blocks=blocks, encoding=encoding, warnings=warnings)
