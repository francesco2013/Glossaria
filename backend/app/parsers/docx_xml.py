"""Low-level WordprocessingML extraction with stable element path locators."""

from __future__ import annotations

import re
from typing import Any, Iterator

from app.models import Block
from app.parsers.utils import clean_inline, clean_text

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


def w(tag: str) -> str:
    return f"{{{W_NS}}}{tag}"


_MONO_FONT_RE = re.compile(
    r"consolas|courier|menlo|monaco|source code|fira code|dejavu sans mono|"
    r"jetbrains|inconsolata|liberation mono|cascadia|roboto mono|sf mono",
    re.IGNORECASE,
)
_CONTAINER_TAGS = {
    w("sdt"),
    w("sdtContent"),
    w("customXml"),
    w("smartTag"),
    w("ins"),
}


def element_path(element: Any) -> list[int]:
    path: list[int] = []
    current = element
    while current is not None:
        parent = current.getparent()
        if parent is None:
            break
        index = 0
        for sibling in parent:
            if sibling is current:
                break
            index += 1
        path.append(index)
        current = parent
    return list(reversed(path))


def resolve_path(root: Any, path: list[int]) -> Any | None:
    current = root
    for index in path:
        try:
            current = current[index]
        except (IndexError, TypeError):
            return None
    return current


def element_ancestor(element: Any, tag: str, stop: Any | None = None) -> Any | None:
    current = element
    while current is not None and current is not stop:
        if current.tag == tag:
            return current
        current = current.getparent()
    return None


def _outermost_textboxes(node: Any) -> Iterator[Any]:
    for candidate in node.iter(w("txbxContent")):
        parent = candidate.getparent()
        nested = False
        while parent is not None and parent is not node:
            if parent.tag == w("txbxContent"):
                nested = True
                break
            parent = parent.getparent()
        if not nested:
            yield candidate


def paragraph_text(paragraph: Any) -> str:
    parts: list[str] = []

    def visit(node: Any) -> None:
        for child in node:
            tag = child.tag
            if tag == w("txbxContent"):
                continue
            if tag == w("t"):
                parts.append(child.text or "")
            elif tag == w("tab"):
                parts.append("\t")
            elif tag in (w("br"), w("cr")):
                parts.append("\n")
            elif tag == w("noBreakHyphen"):
                parts.append("-")
            elif tag in (w("pPr"), w("rPr"), w("instrText")):
                continue
            else:
                visit(child)

    visit(paragraph)
    return clean_text("".join(parts))


def _run_text(run: Any) -> str:
    parts: list[str] = []
    for child in run:
        tag = child.tag
        if tag == w("t"):
            parts.append(child.text or "")
        elif tag == w("tab"):
            parts.append("\t")
        elif tag in (w("br"), w("cr")):
            parts.append("\n")
        elif tag == w("noBreakHyphen"):
            parts.append("-")
    return "".join(parts)


def _run_fonts(paragraph: Any) -> list[str]:
    fonts: list[str] = []
    for run in paragraph.iter(w("r")):
        if element_ancestor(run, w("txbxContent"), stop=paragraph) is not None:
            continue
        if not _run_text(run).strip():
            continue
        rpr = run.find(w("rPr"))
        if rpr is None:
            continue
        rfonts = rpr.find(w("rFonts"))
        if rfonts is None:
            continue
        name = rfonts.get(w("ascii")) or rfonts.get(w("hAnsi"))
        if name:
            fonts.append(name)
    return fonts


def _style_names(paragraph: Any) -> tuple[str, str]:
    style_id = ""
    style_name = ""
    ppr = paragraph.find(w("pPr"))
    if ppr is not None:
        pstyle = ppr.find(w("pStyle"))
        if pstyle is not None:
            style_id = pstyle.get(w("val")) or ""
    return style_name, style_id


def _paragraph_block(paragraph: Any, style_names: dict[str, str]) -> Block | None:
    text = paragraph_text(paragraph)
    if not text.strip():
        return None
    style_name, style_id = _style_names(paragraph)
    style_name = style_names.get(style_id, style_name) if style_id else style_name
    low_style = style_name.lower()
    low_id = style_id.lower()
    level: int | None = None
    heading_match = re.search(r"heading\s*(\d+)", low_style) or re.search(r"heading(\d+)", low_id)
    if low_style == "title" or low_id == "title":
        level = 1
    elif heading_match:
        level = max(1, min(9, int(heading_match.group(1))))
    elif low_style.startswith("subtitle"):
        level = None
    else:
        ppr = paragraph.find(w("pPr"))
        if ppr is not None:
            outline = ppr.find(w("outlineLvl"))
            if outline is not None:
                try:
                    value = int(outline.get(w("val")))
                    if 0 <= value <= 8:
                        level = value + 1
                except (TypeError, ValueError):
                    pass
    if level is not None:
        return Block(id="", type="heading", text=clean_inline(text), level=level, translatable=True)

    fonts = _run_fonts(paragraph)
    is_mono = bool(fonts) and all(_MONO_FONT_RE.search(font) for font in fonts)
    if "code" in low_style or "preformatted" in low_style or is_mono:
        return Block(id="", type="code", text=text, translatable=False)

    ppr = paragraph.find(w("pPr"))
    num_pr = ppr.find(w("numPr")) if ppr is not None else None
    is_list_style = "list" in low_style or "list" in low_id
    if is_list_style or num_pr is not None:
        ordered = "number" in low_style or "number" in low_id
        list_level = 1
        if num_pr is not None:
            ilvl = num_pr.find(w("ilvl"))
            if ilvl is not None:
                try:
                    list_level = max(1, int(ilvl.get(w("val"))) + 1)
                except (TypeError, ValueError):
                    list_level = 1
            if "number" not in low_style and "bullet" not in low_style:
                ordered = False
        return Block(
            id="",
            type="list_item",
            text=text,
            ordered=ordered,
            level=list_level,
            translatable=True,
            attrs={"list_style": style_name} if style_name else {},
        )
    if "quote" in low_style or "quote" in low_id:
        return Block(id="", type="quote", text=text, translatable=True)
    attrs: dict[str, Any] = {}
    if low_style.startswith("subtitle"):
        attrs["subtitle"] = True
    return Block(id="", type="paragraph", text=text, translatable=True, attrs=attrs)


def _cell_text(cell: Any) -> str:
    parts: list[str] = []

    def visit(node: Any) -> None:
        for child in node:
            if child.tag == w("tbl") or child.tag == w("txbxContent"):
                continue
            if child.tag == w("p"):
                text = paragraph_text(child)
                if text.strip():
                    parts.append(text)
            else:
                visit(child)

    visit(cell)
    return clean_text("\n".join(parts))


def _table_block(table: Any) -> tuple[Block | None, list[int]]:
    rows: list[list[str]] = []
    row_indices: list[int] = []
    header_flags: list[bool] = []
    direct_rows = list(table.findall(w("tr")))
    for row_index, row in enumerate(direct_rows):
        cells = [_cell_text(cell) for cell in row.findall(w("tc"))]
        if not any(cell.strip() for cell in cells):
            continue
        rows.append(cells)
        row_indices.append(row_index)
        is_header = False
        tr_pr = row.find(w("trPr"))
        if tr_pr is not None and tr_pr.find(w("tblHeader")) is not None:
            is_header = True
        header_flags.append(is_header)
    if not rows:
        return None, []
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    header_rows = 0
    for flag in header_flags:
        if flag:
            header_rows += 1
        else:
            break
    return (
        Block(
            id="",
            type="table",
            rows=rows,
            translatable=True,
            attrs={
                "header_rows": header_rows,
                "source": "docx_table",
                "docx_row_indices": row_indices,
            },
        ),
        row_indices,
    )


def extract_part_blocks(root: Any, part_name: str, style_names: dict[str, str]) -> list[Block]:
    blocks: list[Block] = []

    def walk(container: Any) -> None:
        for child in container:
            tag = child.tag
            if tag == w("p"):
                block = _paragraph_block(child, style_names)
                if block is not None:
                    block.attrs = {
                        **(block.attrs or {}),
                        "docx_part": part_name,
                        "docx_path": element_path(child),
                    }
                    blocks.append(block)
                for textbox in _outermost_textboxes(child):
                    walk(textbox)
            elif tag == w("tbl"):
                table_block, _row_indices = _table_block(child)
                if table_block is not None:
                    table_block.attrs = {
                        **(table_block.attrs or {}),
                        "docx_part": part_name,
                        "docx_path": element_path(child),
                    }
                    blocks.append(table_block)
                for textbox in _outermost_textboxes(child):
                    walk(textbox)
            elif tag in _CONTAINER_TAGS:
                walk(child)

    if root.tag == w("document"):
        body = root.find(w("body"))
        if body is not None:
            walk(body)
    elif root.tag in (w("footnotes"), w("endnotes"), w("comments")):
        for entry in root:
            if entry.tag in (w("footnote"), w("endnote"), w("comment")):
                walk(entry)
    else:
        walk(root)
    return blocks


__all__ = [
    "W_NS",
    "XML_SPACE",
    "element_path",
    "extract_part_blocks",
    "paragraph_text",
    "resolve_path",
    "w",
]
