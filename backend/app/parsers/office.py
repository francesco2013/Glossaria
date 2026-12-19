"""Office document parsers: DOCX, ODT, and PPTX."""

from __future__ import annotations

import io
import re
import zipfile
from typing import Any, Iterator

from lxml import etree as ET

from app.models import Block
from app.parsers.base import ParserError, RawParse, register_parser
from app.parsers.docx_xml import extract_part_blocks
from app.parsers.utils import clean_inline, clean_text

# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------

_MONO_FONT_RE = re.compile(
    r"consolas|courier|menlo|monaco|source code|fira code|dejavu sans mono|"
    r"jetbrains|inconsolata|liberation mono|cascadia|roboto mono|sf mono",
    re.IGNORECASE,
)


def _docx_paragraph_text(paragraph: Any) -> str:
    """Collect paragraph text from XML, including hyperlink runs."""
    from docx.oxml.ns import qn

    parts: list[str] = []
    for node in paragraph._p.iter():
        tag = node.tag
        if tag == qn("w:t"):
            parts.append(node.text or "")
        elif tag == qn("w:tab"):
            parts.append("\t")
        elif tag in (qn("w:br"), qn("w:cr")):
            parts.append("\n")
        elif tag == qn("w:noBreakHyphen"):
            parts.append("-")
    return clean_text("".join(parts))


def _docx_run_fonts(paragraph: Any) -> list[str]:
    from docx.oxml.ns import qn

    fonts: list[str] = []
    for run in paragraph.runs:
        if not (run.text or "").strip():
            continue
        name = run.font.name
        if not name:
            rpr = run._r.rPr
            if rpr is not None and rpr.rFonts is not None:
                name = rpr.rFonts.get(qn("w:ascii")) or rpr.rFonts.get(qn("w:hAnsi"))
        if name:
            fonts.append(name)
    return fonts


def _docx_paragraph_block(paragraph: Any) -> Block | None:
    from docx.oxml.ns import qn

    text = _docx_paragraph_text(paragraph)
    if not text.strip():
        return None
    style_name = ""
    style_id = ""
    try:
        if paragraph.style is not None:
            style_name = paragraph.style.name or ""
            style_id = paragraph.style.style_id or ""
    except Exception:
        pass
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
        # Some documents use direct outline levels without heading styles.
        ppr = paragraph._p.pPr
        if ppr is not None:
            outline = ppr.find(qn("w:outlineLvl"))
            if outline is not None:
                try:
                    value = int(outline.get(qn("w:val")))
                    if 0 <= value <= 8:
                        level = value + 1
                except (TypeError, ValueError):
                    pass
    if level is not None:
        return Block(id="", type="heading", text=clean_inline(text), level=level, translatable=True)

    fonts = _docx_run_fonts(paragraph)
    is_mono = bool(fonts) and all(_MONO_FONT_RE.search(font) for font in fonts)
    if "code" in low_style or "preformatted" in low_style or is_mono:
        return Block(id="", type="code", text=text, translatable=False)

    ppr = paragraph._p.pPr
    num_pr = ppr.find(qn("w:numPr")) if ppr is not None else None
    is_list_style = "list" in low_style or "list" in low_id
    if is_list_style or num_pr is not None:
        ordered = "number" in low_style or "number" in low_id
        list_level = 1
        if num_pr is not None:
            ilvl = num_pr.find(qn("w:ilvl"))
            if ilvl is not None:
                try:
                    list_level = max(1, int(ilvl.get(qn("w:val"))) + 1)
                except (TypeError, ValueError):
                    list_level = 1
            if "number" not in low_style and "bullet" not in low_style:
                # Without numbering.xml analysis, bulleted is the safer default.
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


def _iter_docx_block_items(parent: Any) -> Iterator[Any]:
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    if hasattr(parent, "element") and hasattr(parent.element, "body"):
        parent_elm = parent.element.body
    elif hasattr(parent, "_tc"):
        parent_elm = parent._tc
    else:
        parent_elm = parent._element
    for child in parent_elm.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, parent)
        elif child.tag == qn("w:tbl"):
            yield Table(child, parent)


def _docx_cell_text(cell: Any) -> str:
    parts: list[str] = []
    for item in _iter_docx_block_items(cell):
        if hasattr(item, "rows"):  # nested table
            rows = []
            for row in item.rows:
                rows.append(" | ".join(_docx_cell_text(c) for c in row.cells))
            if rows:
                parts.append("\n".join(rows))
        else:
            text = _docx_paragraph_text(item)
            if text.strip():
                parts.append(text)
    return clean_text("\n".join(parts))


def _docx_table_block(table: Any) -> Block | None:
    rows: list[list[str]] = []
    header_flags: list[bool] = []
    for row in table.rows:
        cells = [_docx_cell_text(cell) for cell in row.cells]
        if not any(cell.strip() for cell in cells):
            continue
        rows.append(cells)
        is_header = False
        try:
            tr_pr = row._tr.trPr
            if tr_pr is not None and tr_pr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}tblHeader") is not None:
                is_header = True
        except Exception:
            pass
        header_flags.append(is_header)
    if not rows:
        return None
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    header_rows = 0
    for flag in header_flags:
        if flag:
            header_rows += 1
        else:
            break
    return Block(
        id="",
        type="table",
        rows=rows,
        translatable=True,
        attrs={"header_rows": header_rows, "source": "docx_table"},
    )


def _docx_page_count(data: bytes) -> int | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            app_xml = archive.read("docProps/app.xml")
        match = re.search(rb"<Pages>(\d+)</Pages>", app_xml)
        if match:
            return max(1, int(match.group(1)))
    except Exception:
        pass
    return None


def _docx_extra_parts_warning(data: bytes) -> str | None:
    extras: list[str] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = archive.namelist()
            for label, prefix in (
                ("footnotes", "word/footnotes.xml"),
                ("endnotes", "word/endnotes.xml"),
                ("comments", "word/comments.xml"),
            ):
                if prefix in names:
                    xml = archive.read(prefix)
                    if b"<w:t" in xml:
                        extras.append(label)
    except Exception:
        return None
    if extras:
        return "Some content was not extracted from the DOCX: " + ", ".join(extras) + "."
    return None


@register_parser("docx")
def parse_docx(data: bytes, filename: str | None) -> RawParse:
    try:
        from docx import Document

        document = Document(io.BytesIO(data))
    except Exception as exc:
        raise ParserError(
            "Could not read the DOCX file. It may be corrupt or not a real Word document. "
            f"Details: {exc}"
        ) from exc
    style_names: dict[str, str] = {}
    try:
        for style in document.styles:
            style_id = getattr(style, "style_id", None)
            if style_id:
                style_names[str(style_id)] = str(style.name or style_id)
    except Exception:
        style_names = {}
    blocks: list[Block] = []
    warnings: list[str] = []
    try:
        from lxml import etree

        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())

            def part_sort_key(name: str) -> tuple[str, int]:
                match = re.search(r"(\d+)(?=\.xml$)", name)
                return (name, int(match.group(1)) if match else 0)

            part_names: list[str] = []
            if "word/document.xml" in names:
                part_names.append("word/document.xml")
            part_names.extend(sorted((name for name in names if re.fullmatch(r"word/header\d*\.xml", name)), key=part_sort_key))
            part_names.extend(sorted((name for name in names if re.fullmatch(r"word/footer\d*\.xml", name)), key=part_sort_key))
            part_names.extend(
                name
                for name in ("word/footnotes.xml", "word/endnotes.xml", "word/comments.xml")
                if name in names
            )
            for part_name in part_names:
                try:
                    root = etree.fromstring(archive.read(part_name))
                    blocks.extend(extract_part_blocks(root, part_name, style_names))
                except Exception as exc:
                    warnings.append(f"{part_name} could not be fully read: {exc}")
    except zipfile.BadZipFile as exc:
        raise ParserError(
            "Could not read the DOCX file. It may be corrupt or not a real Word document. "
            f"Details: {exc}"
        ) from exc
    if not blocks:
        warnings.append("No readable text was found in the DOCX file.")
    title = None
    try:
        title = (document.core_properties.title or "").strip() or None
    except Exception:
        pass
    return RawParse(
        blocks=blocks,
        title=title,
        warnings=warnings,
        page_count=_docx_page_count(data),
    )


# ---------------------------------------------------------------------------
# ODT
# ---------------------------------------------------------------------------

_NS = {
    "office": "urn:oasis:names:tc:opendocument:xmlns:office:1.0",
    "text": "urn:oasis:names:tc:opendocument:xmlns:text:1.0",
    "table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0",
    "style": "urn:oasis:names:tc:opendocument:xmlns:style:1.0",
    "meta": "urn:oasis:names:tc:opendocument:xmlns:meta:1.0",
    "dc": "http://purl.org/dc/elements/1.1/",
    "draw": "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0",
}


def _q(prefix: str, name: str) -> str:
    return f"{{{_NS[prefix]}}}{name}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _odt_element_path(element: Any) -> list[int]:
    parts: list[int] = []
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
        parts.append(index)
        current = parent
    return list(reversed(parts))


def _odt_text(element: ET.Element) -> str:
    parts: list[str] = []

    def visit(node: ET.Element) -> None:
        name = _local(node.tag)
        if name in ("note", "annotation", "bookmark", "bookmark-start", "bookmark-end", "reference-mark"):
            return
        if node.text:
            parts.append(node.text)
        for child in node:
            child_name = _local(child.tag)
            if child_name == "s":
                count = child.get(_q("text", "c"))
                try:
                    parts.append(" " * max(1, min(200, int(count or "1"))))
                except ValueError:
                    parts.append(" ")
            elif child_name == "tab":
                parts.append("\t")
            elif child_name == "line-break":
                parts.append("\n")
            elif child_name in ("note", "annotation", "bookmark", "bookmark-start", "bookmark-end", "reference-mark"):
                pass
            else:
                visit(child)
            if child.tail:
                parts.append(child.tail)

    visit(element)
    return clean_text("".join(parts))


def _odt_style_name(element: ET.Element) -> str:
    return element.get(_q("text", "style-name")) or element.get(_q("table", "style-name")) or ""


def _odt_list_kinds(archive: zipfile.ZipFile) -> dict[str, bool]:
    ordered: dict[str, bool] = {}
    try:
        styles = ET.fromstring(archive.read("styles.xml"))
    except Exception:
        return ordered
    for element in styles.iter():
        if _local(element.tag) != "list-style":
            continue
        name = element.get(_q("style", "name"))
        if not name:
            continue
        has_number = any(_local(child.tag) == "list-level-style-number" for child in element)
        ordered[name] = has_number
    return ordered


def _odt_paragraph_block(
    element: ET.Element,
    *,
    list_ctx: dict[str, Any] | None,
) -> Block | None:
    text = _odt_text(element)
    if not text.strip():
        return None
    locator = {"odt_path": _odt_element_path(element)}
    if list_ctx is not None:
        return Block(
            id="",
            type="list_item",
            text=text,
            ordered=bool(list_ctx.get("ordered")),
            level=int(list_ctx.get("level", 1)),
            translatable=True,
            attrs=locator,
        )
    style = _odt_style_name(element).lower()
    attrs: dict[str, Any] = {}
    if style:
        attrs["style"] = style
    attrs.update(locator)
    if "code" in style or "preformatted" in style or "source" in style:
        return Block(id="", type="code", text=text, translatable=False, attrs=attrs)
    heading_match = re.search(r"heading[ _-]?(\d+)", style)
    if "title" in style and "subtitle" not in style:
        return Block(
            id="",
            type="heading",
            text=clean_inline(text),
            level=1,
            translatable=True,
            attrs=attrs,
        )
    if heading_match:
        return Block(
            id="",
            type="heading",
            text=clean_inline(text),
            level=max(1, min(9, int(heading_match.group(1)))),
            translatable=True,
            attrs=attrs,
        )
    if "subtitle" in style:
        attrs["subtitle"] = True
    if "quote" in style or "quotation" in style:
        return Block(id="", type="quote", text=text, translatable=True, attrs=attrs)
    return Block(id="", type="paragraph", text=text, translatable=True, attrs=attrs)


def _odt_cell_text(cell: ET.Element) -> str:
    parts: list[str] = []
    for element in cell.iter():
        if element is cell:
            continue
        if _local(element.tag) in ("p", "h"):
            text = _odt_text(element)
            if text.strip():
                parts.append(text)
    return clean_text("\n".join(parts))


def _odt_table_block(table: ET.Element) -> Block | None:
    rows: list[list[str]] = []
    header_flags: list[bool] = []

    def collect(container: ET.Element, in_header: bool = False) -> None:
        for child in container:
            name = _local(child.tag)
            if name == "table-header-rows":
                collect(child, True)
            elif name in ("table-rows", "table-row-group"):
                collect(child, in_header)
            elif name == "table-row":
                cells: list[str] = []
                for cell in child:
                    cname = _local(cell.tag)
                    if cname not in ("table-cell", "covered-table-cell"):
                        continue
                    text = _odt_cell_text(cell) if cname == "table-cell" else ""
                    try:
                        repeat = int(cell.get(_q("table", "number-columns-repeated")) or "1")
                    except ValueError:
                        repeat = 1
                    repeat = max(1, min(repeat, 64))
                    cells.extend([text] * repeat)
                while cells and not cells[-1].strip():
                    cells.pop()
                if not cells or not any(cell.strip() for cell in cells):
                    continue
                try:
                    row_repeat = int(child.get(_q("table", "number-rows-repeated")) or "1")
                except ValueError:
                    row_repeat = 1
                row_repeat = max(1, min(row_repeat, 64))
                for _ in range(row_repeat):
                    rows.append(list(cells))
                    header_flags.append(in_header)

    collect(table)
    if not rows:
        return None
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    header_rows = 0
    for flag in header_flags:
        if flag:
            header_rows += 1
        else:
            break
    return Block(
        id="",
        type="table",
        rows=rows,
        translatable=True,
        attrs={
            "header_rows": header_rows,
            "source": "odt_table",
            "odt_path": _odt_element_path(table),
        },
    )


def _walk_odt(
    container: ET.Element,
    blocks: list[Block],
    ordered_lists: dict[str, bool],
    list_ctx: dict[str, Any] | None = None,
) -> None:
    for element in container:
        name = _local(element.tag)
        if name == "h":
            text = _odt_text(element)
            if text.strip():
                try:
                    level = max(1, min(9, int(element.get(_q("text", "outline-level")) or "1")))
                except ValueError:
                    level = 1
                blocks.append(
                    Block(
                        id="",
                        type="heading",
                        text=clean_inline(text),
                        level=level,
                        translatable=True,
                        attrs={"odt_path": _odt_element_path(element)},
                    )
                )
        elif name == "p":
            block = _odt_paragraph_block(element, list_ctx=list_ctx)
            if block:
                blocks.append(block)
        elif name == "list":
            style = _odt_style_name(element)
            ordered = ordered_lists.get(style, "number" in style.lower())
            level = 1 if list_ctx is None else int(list_ctx.get("level", 1)) + 1
            for item in element:
                if _local(item.tag) != "list-item":
                    continue
                item_ctx = {"ordered": ordered, "level": level}
                _walk_odt(item, blocks, ordered_lists, list_ctx=item_ctx)
        elif name == "list-item":
            # A list-item outside a list: fall back to list level 1.
            _walk_odt(element, blocks, ordered_lists, list_ctx=list_ctx or {"ordered": False, "level": 1})
        elif name == "table":
            table_block = _odt_table_block(element)
            if table_block:
                blocks.append(table_block)
        elif name == "section":
            _walk_odt(element, blocks, ordered_lists, list_ctx=list_ctx)
        elif name in (
            "table-of-content",
            "alphabetical-index",
            "illustration-index",
            "object-index",
            "user-index",
            "bibliography",
            "index-body",
            "sequence-decls",
            "tracked-changes",
            "change-info",
            "soft-page-break",
            "bookmark",
            "bookmark-start",
            "bookmark-end",
            "reference-mark",
        ):
            continue
        else:
            # Titles, frames, text boxes, and sections may wrap paragraphs.
            _walk_odt(element, blocks, ordered_lists, list_ctx=list_ctx)


def _odt_meta(archive: zipfile.ZipFile) -> tuple[str | None, int | None]:
    title = None
    pages = None
    try:
        meta = ET.fromstring(archive.read("meta.xml"))
    except Exception:
        return title, pages
    for element in meta.iter():
        name = _local(element.tag)
        if name == "title" and element.text and element.text.strip():
            title = element.text.strip()
        elif name == "document-statistic":
            raw_pages = element.get(_q("meta", "page-count"))
            if raw_pages and raw_pages.isdigit():
                pages = max(1, int(raw_pages))
    return title, pages


@register_parser("odt")
def parse_odt(data: bytes, filename: str | None) -> RawParse:
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except Exception as exc:
        raise ParserError(f"Could not read the ODT file: it is not a valid OpenDocument archive. Details: {exc}") from exc
    with archive:
        try:
            content = ET.fromstring(archive.read("content.xml"))
        except KeyError as exc:
            raise ParserError("Could not read the ODT file: content.xml is missing.") from exc
        except ET.ParseError as exc:
            raise ParserError(f"Could not parse the ODT content XML: {exc}") from exc
        body = content.find(".//office:document-content/office:body/office:text", _NS)
        if body is None:
            body = content.find(".//office:body/office:text", _NS)
        if body is None:
            raise ParserError("Could not read the ODT file: no text body was found.")
        ordered_lists = _odt_list_kinds(archive)
        blocks: list[Block] = []
        _walk_odt(body, blocks, ordered_lists)
        title, pages = _odt_meta(archive)
    warnings: list[str] = []
    if not blocks:
        warnings.append("No readable text was found in the ODT file.")
    return RawParse(blocks=blocks, title=title, warnings=warnings, page_count=pages)


# ---------------------------------------------------------------------------
# PPTX
# ---------------------------------------------------------------------------


def _pptx_paragraph_is_bulleted(paragraph: Any, shape: Any) -> tuple[bool, bool]:
    """Return (is_bulleted, is_ordered) for a PowerPoint paragraph."""
    from pptx.oxml.ns import qn

    ppr = paragraph._p.pPr
    is_bulleted = False
    is_ordered = False
    if ppr is not None:
        if ppr.find(qn("a:buNone")) is not None:
            return False, False
        if ppr.find(qn("a:buAutoNum")) is not None:
            is_bulleted, is_ordered = True, True
        elif ppr.find(qn("a:buChar")) is not None or ppr.find(qn("a:buBlip")) is not None:
            is_bulleted = True
    if not is_bulleted and ppr is None:
        try:
            if shape.is_placeholder:
                from pptx.enum.shapes import PP_PLACEHOLDER

                ptype = shape.placeholder_format.type
                if ptype not in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE, PP_PLACEHOLDER.SUBTITLE):
                    is_bulleted = True
        except Exception:
            pass
    if paragraph.level and paragraph.level > 0:
        is_bulleted = True
    return is_bulleted, is_ordered


def _iter_pptx_shapes(shapes: Any, prefix: tuple[int, ...] = ()) -> Iterator[tuple[Any, tuple[int, ...]]]:
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    for index, shape in enumerate(shapes):
        path = (*prefix, index)
        try:
            if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                yield from _iter_pptx_shapes(shape.shapes, path)
                continue
        except Exception:
            pass
        yield shape, path


def _pptx_slide_blocks(slide: Any, slide_no: int, counts: dict[str, int]) -> list[Block]:
    from pptx.enum.shapes import PP_PLACEHOLDER

    out: list[Block] = []
    for shape, shape_path in _iter_pptx_shapes(slide.shapes):
        shape_attrs: dict[str, Any] = {
            "slide": slide_no,
            "shape": shape.name,
            "pptx_shape_path": list(shape_path),
        }
        if getattr(shape, "has_table", False):
            table = shape.table
            rows: list[list[str]] = []
            for row in table.rows:
                cells = [clean_text(cell.text) for cell in row.cells]
                if any(cell.strip() for cell in cells):
                    rows.append(cells)
            if rows:
                width = max(len(row) for row in rows)
                rows = [row + [""] * (width - len(row)) for row in rows]
                try:
                    header_rows = 1 if table.first_row else 0
                except Exception:
                    header_rows = 0
                out.append(
                    Block(
                        id="",
                        type="table",
                        rows=rows,
                        translatable=True,
                        attrs={
                            **shape_attrs,
                            "header_rows": header_rows,
                            "source": "pptx_table",
                        },
                    )
                )
            continue
        if getattr(shape, "has_chart", False):
            counts["charts"] += 1
            continue
        try:
            if shape.shape_type == 13:  # MSO_SHAPE_TYPE.PICTURE
                counts["pictures"] += 1
                continue
        except Exception:
            pass
        if not getattr(shape, "has_text_frame", False):
            continue
        text_frame = shape.text_frame
        is_title = False
        is_subtitle = False
        try:
            if shape.is_placeholder:
                ptype = shape.placeholder_format.type
                is_title = ptype in (PP_PLACEHOLDER.TITLE, PP_PLACEHOLDER.CENTER_TITLE)
                is_subtitle = ptype == PP_PLACEHOLDER.SUBTITLE
        except Exception:
            pass
        if not is_title and "title" in (shape.name or "").lower() and "subtitle" not in (shape.name or "").lower():
            is_title = True
        for paragraph_index, paragraph in enumerate(text_frame.paragraphs):
            raw_text = paragraph.text or ""
            text = clean_text(raw_text.replace("\x0b", "\n"))
            if not text.strip():
                continue
            paragraph_attrs = {
                **shape_attrs,
                "pptx_paragraph_index": paragraph_index,
            }
            if is_title:
                out.append(
                    Block(
                        id="",
                        type="heading",
                        text=clean_inline(text),
                        level=1,
                        translatable=True,
                        attrs=paragraph_attrs,
                    )
                )
                continue
            bulleted, ordered = _pptx_paragraph_is_bulleted(paragraph, shape)
            attrs: dict[str, Any] = dict(paragraph_attrs)
            if bulleted:
                out.append(
                    Block(
                        id="",
                        type="list_item",
                        text=text,
                        ordered=ordered,
                        level=min(9, int(paragraph.level or 0) + 1),
                        translatable=True,
                        attrs=attrs,
                    )
                )
            else:
                if is_subtitle:
                    attrs["subtitle"] = True
                out.append(Block(id="", type="paragraph", text=text, translatable=True, attrs=attrs))
    # Speaker notes are content too; include them after the slide body.
    try:
        if slide.has_notes_slide:
            notes_frame = slide.notes_slide.notes_text_frame
            notes = clean_text(notes_frame.text if notes_frame is not None else "")
            if notes.strip():
                for line_index, line in enumerate(notes.split("\n")):
                    line = clean_inline(line)
                    if line:
                        out.append(
                            Block(
                                id="",
                                type="paragraph",
                                text=line,
                                translatable=True,
                                attrs={
                                    "slide": slide_no,
                                    "speaker_notes": True,
                                    "pptx_notes_line": line_index,
                                },
                            )
                        )
    except Exception:
        pass
    return out


@register_parser("pptx")
def parse_pptx(data: bytes, filename: str | None) -> RawParse:
    try:
        from pptx import Presentation

        presentation = Presentation(io.BytesIO(data))
    except Exception as exc:
        raise ParserError(
            "Could not read the PPTX file. It may be corrupt or not a real PowerPoint presentation. "
            f"Details: {exc}"
        ) from exc
    blocks: list[Block] = []
    counts = {"pictures": 0, "charts": 0}
    slides = list(presentation.slides)
    for index, slide in enumerate(slides, start=1):
        try:
            blocks.extend(_pptx_slide_blocks(slide, index, counts))
        except Exception as exc:
            raise ParserError(f"Could not read slide {index} of the presentation: {exc}") from exc
    warnings: list[str] = []
    media = []
    if counts["pictures"]:
        media.append(f"{counts['pictures']} picture(s)")
    if counts["charts"]:
        media.append(f"{counts['charts']} chart(s)")
    if media:
        warnings.append(
            " and ".join(media)
            + " were not OCR-extracted or parsed from the presentation; only text, tables, and speaker notes were extracted."
        )
    if not blocks:
        warnings.append("No readable text was found in the PowerPoint presentation.")
    title = None
    try:
        title = (presentation.core_properties.title or "").strip() or None
    except Exception:
        pass
    return RawParse(
        blocks=blocks,
        title=title,
        warnings=warnings,
        page_count=len(slides),
        source_data={"slides": len(slides)},
    )
