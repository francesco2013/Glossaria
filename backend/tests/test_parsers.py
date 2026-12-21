"""Unit tests for every document parser in the registry."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.parsers import (
    ParserError,
    UnsupportedFormatError,
    parse_bytes,
    parse_pasted_text,
    registered_formats,
)
from app.parsers.ocr import OCRUnavailableError


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _types(doc):
    return [block.type for block in doc.blocks]


def _png_bytes(width: int = 600, height: int = 180, text: str | None = "Scanned sample") -> bytes:
    image = Image.new("RGB", (width, height), "white")
    if text:
        ImageDraw.Draw(image).text((20, 60), text, fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Plain text / Markdown / paste
# ---------------------------------------------------------------------------


def test_registry_contains_every_required_format():
    formats = set(registered_formats())
    for required in (
        "txt", "md", "pdf", "docx", "odt", "pptx", "xlsx", "csv", "html", "epub",
        "rtf", "srt", "vtt", "json", "yaml", "po", "image",
    ):
        assert required in formats


def test_plain_text_blocks_lists_and_metadata():
    doc = parse_bytes(
        b"Hello world. This is the first paragraph.\n\n- one\n- two\n\n1. first\n2. second\n",
        "notes.txt",
    )
    assert doc.format == "txt"
    assert doc.default_export == "txt"
    assert doc.metadata.format_label == "Plain text"
    assert _types(doc) == ["paragraph", "list_item", "list_item", "list_item", "list_item"]
    assert [block.ordered for block in doc.blocks[1:]] == [False, False, True, True]
    assert doc.metadata.word_count > 0
    assert doc.metadata.block_count == len(doc.blocks)
    assert doc.metadata.translatable_block_count == len(doc.blocks)
    assert doc.title == "notes"
    assert doc.detected_language == "en"
    assert doc.detected_language_confidence is not None
    assert 0 < doc.detected_language_confidence <= 1


def test_plain_text_legacy_encoding_and_language_detection():
    text = "Esta es una oración escrita en español para comprobar la detección de idioma y la codificación."
    data = text.encode("cp1252")
    doc = parse_bytes(data, "carta.txt")
    assert "oración" in doc.blocks[0].text
    assert doc.detected_language == "es"
    assert doc.detected_language_confidence is not None
    assert 0 < doc.detected_language_confidence <= 1


def test_markdown_structure_frontmatter_and_raw_html():
    markdown = (
        "---\ntitle: Demo\n---\n\n"
        "# Heading One\n\n"
        "Paragraph with **bold**, [a link](https://example.com), and `inline` code.\n\n"
        "- alpha\n- beta\n\n"
        "1. first\n2. second\n\n"
        "> A quoted sentence.\n\n"
        "| Name | Value |\n| --- | --- |\n| A | 1 |\n| B | 2 |\n\n"
        "```python\nprint('hi')\n```\n\n"
        "<div><p>HTML paragraph inside Markdown.</p></div>\n"
    )
    doc = parse_bytes(markdown.encode(), "article.md")
    assert doc.format == "md"
    assert doc.title == "Heading One"
    assert doc.default_export == "md"
    types = _types(doc)
    assert types[0] == "code"  # front matter is kept verbatim
    assert doc.blocks[0].attrs.get("frontmatter") is True
    assert doc.blocks[0].translatable is False
    assert "heading" in types
    paragraph = next(block for block in doc.blocks if block.type == "paragraph" and "Paragraph with" in block.text)
    assert "bold" in paragraph.text and "a link" in paragraph.text
    list_items = [block for block in doc.blocks if block.type == "list_item"]
    assert [item.ordered for item in list_items] == [False, False, True, True]
    quote = next(block for block in doc.blocks if block.type == "quote")
    assert quote.text == "A quoted sentence."
    table = next(block for block in doc.blocks if block.type == "table")
    assert table.rows == [["Name", "Value"], ["A", "1"], ["B", "2"]]
    assert table.attrs.get("header_rows") == 1
    code = next(block for block in doc.blocks if block.type == "code" and not block.attrs.get("frontmatter"))
    assert code.text == "print('hi')"
    assert code.attrs.get("language") == "python"
    assert code.translatable is False
    assert any(block.type == "paragraph" and "HTML paragraph" in block.text for block in doc.blocks)


def test_pasted_text_auto_detects_markdown_versus_plain_text():
    markdown_doc = parse_pasted_text("# Heading\n\nSome text.\n\n- point\n")
    assert markdown_doc.format == "md"
    assert "heading" in _types(markdown_doc)
    plain_doc = parse_pasted_text("Just a plain line with no structure markers.")
    assert plain_doc.format == "txt"
    assert plain_doc.blocks[0].type == "paragraph"
    forced = parse_pasted_text("# Not a heading when forced to text", "txt")
    assert forced.format == "txt"
    with pytest.raises(ParserError):
        parse_pasted_text("   ")


def test_unsupported_missing_and_corrupt_files():
    with pytest.raises(UnsupportedFormatError):
        parse_bytes(b"data", "archive.xyz")
    with pytest.raises(ParserError):
        parse_bytes(b"", "empty.txt")
    with pytest.raises(ParserError):
        parse_bytes(b"this is not a pdf", "broken.pdf")


# ---------------------------------------------------------------------------
# HTML
# ---------------------------------------------------------------------------


def test_html_parser_preserves_structure_and_skips_scripts():
    html = """<!doctype html><html><head><title>Sample Page</title>
    <style>.hidden { color: red; }</style><script>alert('script text')</script></head>
    <body>
      <header><h1>Page Title</h1></header>
      <p>Intro <strong>bold</strong> text with <a href="/x">a link</a>.</p>
      <ul><li>Alpha<ul><li>Nested bullet</li></ul></li><li>Beta</li></ul>
      <ol><li>First step</li><li>Second step</li></ol>
      <table><caption>Summary table</caption>
        <thead><tr><th>A</th><th>B</th></tr></thead>
        <tbody><tr><td>1</td><td>2</td></tr></tbody>
      </table>
      <pre><code class="language-python">print("hello")</code></pre>
      <blockquote><p>A wise quotation.</p></blockquote>
      <div>Loose text in a div.</div>
      <img src="photo.png" alt="A photo">
    </body></html>"""
    doc = parse_bytes(html.encode(), "page.html")
    assert doc.format == "html"
    assert doc.title == "Sample Page"
    assert doc.default_export == "html"
    assert doc.blocks[0].type == "heading" and doc.blocks[0].text == "Page Title"
    assert doc.blocks[0].level == 1
    paragraph = next(block for block in doc.blocks if block.type == "paragraph" and "Intro" in block.text)
    assert "bold" in paragraph.text and "a link" in paragraph.text
    items = [(block.text, block.level, block.ordered) for block in doc.blocks if block.type == "list_item"]
    assert ("Alpha", 1, False) in items
    assert ("Nested bullet", 2, False) in items
    assert ("First step", 1, True) in items
    caption_texts = [block.text for block in doc.blocks if block.type == "caption"]
    assert "Summary table" in caption_texts
    table = next(block for block in doc.blocks if block.type == "table")
    assert table.rows == [["A", "B"], ["1", "2"]]
    assert table.attrs.get("header_rows") == 1
    code = next(block for block in doc.blocks if block.type == "code")
    assert code.text == 'print("hello")' and code.attrs.get("language") == "python"
    assert code.translatable is False
    quote = next(block for block in doc.blocks if block.type == "quote")
    assert quote.text == "A wise quotation."
    assert any(block.type == "paragraph" and "Loose text" in block.text for block in doc.blocks)
    all_text = " ".join(str(block.text) + " " + " ".join(" ".join(row) for row in (block.rows or [])) for block in doc.blocks)
    assert "script text" not in all_text
    assert "color: red" not in all_text
    assert any("image" in warning.lower() for warning in doc.warnings)



def test_html_parser_respects_declared_legacy_charset():
    html = (
        '<html><head><meta charset="windows-1252"><title>Café</title></head>'
        '<body><p>Crème brûlée and déjà vu.</p></body></html>'
    ).encode("cp1252")
    doc = parse_bytes(html, "legacy.html")
    assert doc.title == "Café"
    assert any("Crème brûlée and déjà vu." in block.text for block in doc.blocks)
    assert doc.metadata.encoding and doc.metadata.encoding.lower() in ("cp1252", "windows-1252")


# ---------------------------------------------------------------------------
# Subtitles
# ---------------------------------------------------------------------------


def test_srt_parser_keeps_timing_and_normalizes_text():
    srt = (
        "1\n00:00:01,000 --> 00:00:03,500\nHello <i>world</i>!\n\n"
        "2\n00:00:04,000 --> 00:00:06,250\nSecond cue line one\nline two\n"
    )
    doc = parse_bytes(srt.encode(), "movie.srt")
    assert doc.format == "srt"
    assert doc.default_export == "srt"
    assert doc.title == "movie"
    assert [(block.start, block.end) for block in doc.blocks] == [
        ("00:00:01.000", "00:00:03.500"),
        ("00:00:04.000", "00:00:06.250"),
    ]
    assert doc.blocks[0].text == "Hello world!"
    assert doc.blocks[1].text == "Second cue line one\nline two"
    assert all(block.type == "subtitle" for block in doc.blocks)
    with pytest.raises(ParserError):
        parse_bytes(b"1\nThis cue has no timing line\n", "bad.srt")


def test_vtt_parser_skips_header_metadata_notes_and_voices():
    vtt = (
        "WEBVTT\nKind: captions\nLanguage: en\n\n"
        "cue-1\n00:00:01.000 --> 00:00:03.000 align:start\nHello <v Bob>there</v>\n\n"
        "NOTE this note is not a cue\n\n"
        "00:04.000 --> 00:06.500\nSecond &amp; final cue\n"
    )
    doc = parse_bytes(vtt.encode(), "movie.vtt")
    assert doc.format == "vtt"
    assert doc.default_export == "vtt"
    assert [block.text for block in doc.blocks] == ["Hello Bob: there", "Second & final cue"]
    assert doc.blocks[1].start == "00:00:04.000"
    assert doc.blocks[1].end == "00:00:06.500"
    with pytest.raises(ParserError):
        parse_bytes(b"00:00:01.000 --> 00:00:02.000\nNo header\n", "bad.vtt")


# ---------------------------------------------------------------------------
# Tabular files
# ---------------------------------------------------------------------------


def test_csv_parser_sniffs_delimiter_and_pads_rows():
    data = (
        'name;score;note\n'
        'Alice;10;"Likes, commas"\n'
        'Bob;7;"Line one\nLine two"\n'
        'Carol;8\n'
        '\n'
        'Dave;9;Last"quote"\n'
    ).encode()
    doc = parse_bytes(data, "scores.csv")
    assert doc.format == "csv"
    assert doc.default_export == "csv"
    table = doc.blocks[0]
    assert table.type == "table"
    assert table.attrs.get("delimiter") == ";"
    assert table.attrs.get("header_rows") == 1
    assert table.rows[0] == ["name", "score", "note"]
    assert table.rows[1] == ["Alice", "10", "Likes, commas"]
    assert table.rows[2] == ["Bob", "7", "Line one\nLine two"]
    assert table.rows[3] == ["Carol", "8", ""]
    assert table.rows[4] == ["Dave", "9", 'Last"quote"']
    assert all(len(row) == 3 for row in table.rows)


def test_csv_empty_file_raises_clear_error():
    with pytest.raises(ParserError, match="no data rows"):
        parse_bytes(b"\n\n", "empty.csv")


def test_xlsx_parser_reads_sheets_and_keeps_formula_text():
    from openpyxl import Workbook

    workbook = Workbook()
    people = workbook.active
    people.title = "People"
    people.append(["Name", "City"])
    people.append(["Alice", "Paris"])
    people.append(["Bob", None])
    totals = workbook.create_sheet("Totals")
    totals.append(["Amount", 10])
    totals.append(["Double", "=SUM(B1:B1)"])
    buffer = io.BytesIO()
    workbook.save(buffer)

    doc = parse_bytes(buffer.getvalue(), "book.xlsx")
    assert doc.format == "xlsx"
    assert doc.default_export == "xlsx"
    tables = [block for block in doc.blocks if block.type == "table"]
    assert [table.attrs.get("sheet_name") for table in tables] == ["People", "Totals"]
    assert tables[0].rows == [["Name", "City"], ["Alice", "Paris"], ["Bob", ""]]
    assert tables[1].rows[1][1] == "=SUM(B1:B1)"
    assert any("formula" in warning.lower() for warning in doc.warnings)
    assert doc.metadata.table_count == 2


# ---------------------------------------------------------------------------
# Office formats
# ---------------------------------------------------------------------------


def test_docx_parser_preserves_headings_lists_tables_and_code():
    from docx import Document

    document = Document()
    document.add_heading("Document Title", level=1)
    document.add_paragraph("An ordinary introductory paragraph.")
    document.add_paragraph("First bullet", style="List Bullet")
    document.add_paragraph("Second bullet", style="List Bullet")
    document.add_paragraph("Step one", style="List Number")
    document.add_paragraph("A quotation in a formal style.", style="Quote")
    table = document.add_table(rows=2, cols=2)
    table.style = "Table Grid"
    table.cell(0, 0).text = "Name"
    table.cell(0, 1).text = "Role"
    table.cell(1, 0).text = "Ada"
    table.cell(1, 1).text = "Engineer"
    code_paragraph = document.add_paragraph()
    code_paragraph.add_run("print('hello')").font.name = "Consolas"
    document.core_properties.title = "My Word Document"
    buffer = io.BytesIO()
    document.save(buffer)

    doc = parse_bytes(buffer.getvalue(), "report.docx")
    assert doc.format == "docx"
    assert doc.title == "My Word Document"
    assert doc.default_export == "docx"
    types = _types(doc)
    assert types[0] == "heading"
    assert doc.blocks[0].text == "Document Title"
    assert "paragraph" in types and "list_item" in types and "table" in types
    assert any(block.type == "quote" for block in doc.blocks)
    bullets = [block for block in doc.blocks if block.type == "list_item" and block.ordered is False]
    numbers = [block for block in doc.blocks if block.type == "list_item" and block.ordered is True]
    assert [block.text for block in bullets] == ["First bullet", "Second bullet"]
    assert [block.text for block in numbers] == ["Step one"]
    table_block = next(block for block in doc.blocks if block.type == "table")
    assert table_block.rows == [["Name", "Role"], ["Ada", "Engineer"]]
    code = next(block for block in doc.blocks if block.type == "code")
    assert code.text == "print('hello')" and code.translatable is False


def _minimal_odt() -> bytes:
    content = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
  xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
  xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
  xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
  office:version="1.2">
  <office:body><office:text>
    <text:h text:outline-level="1">Report Heading</text:h>
    <text:p text:style-name="P1">First paragraph in the document.</text:p>
    <text:list text:style-name="L1">
      <text:list-item><text:p>Bullet one</text:p></text:list-item>
      <text:list-item><text:p>Bullet two</text:p></text:list-item>
    </text:list>
    <text:list text:style-name="L2">
      <text:list-item><text:p>Ordered one</text:p></text:list-item>
    </text:list>
    <table:table>
      <table:table-header-rows>
        <table:table-row>
          <table:table-cell><text:p>Header 1</text:p></table:table-cell>
          <table:table-cell><text:p>Header 2</text:p></table:table-cell>
        </table:table-row>
      </table:table-header-rows>
      <table:table-row>
        <table:table-cell><text:p>Value 1</text:p></table:table-cell>
        <table:table-cell><text:p>Value 2</text:p></table:table-cell>
      </table:table-row>
    </table:table>
  </office:text></office:body>
</office:document-content>"""
    styles = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles
  xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0"
  xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"
  office:version="1.2">
  <office:styles>
    <text:list-style style:name="L1">
      <text:list-level-style-bullet text:level="1" text:bullet-char="•"/>
    </text:list-style>
    <text:list-style style:name="L2">
      <text:list-level-style-number text:level="1" style:num-format="1"/>
    </text:list-style>
  </office:styles>
</office:document-styles>"""
    meta = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-meta
  xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0"
  xmlns:dc="http://purl.org/dc/elements/1.1/" office:version="1.2">
  <office:meta>
    <dc:title>ODT Sample Title</dc:title>
    <meta:document-statistic meta:page-count="2"/>
  </office:meta>
</office:document-meta>"""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        archive.writestr("content.xml", content)
        archive.writestr("styles.xml", styles)
        archive.writestr("meta.xml", meta)
    return buffer.getvalue()


def test_odt_parser_lists_tables_and_metadata():
    doc = parse_bytes(_minimal_odt(), "notes.odt")
    assert doc.format == "odt"
    assert doc.title == "ODT Sample Title"
    assert doc.default_export == "odt"
    assert doc.metadata.page_count == 2
    assert doc.metadata.page_count_estimated is False
    assert doc.blocks[0].type == "heading" and doc.blocks[0].text == "Report Heading"
    lists = [block for block in doc.blocks if block.type == "list_item"]
    assert [(block.text, block.ordered) for block in lists] == [
        ("Bullet one", False),
        ("Bullet two", False),
        ("Ordered one", True),
    ]
    table = next(block for block in doc.blocks if block.type == "table")
    assert table.rows == [["Header 1", "Header 2"], ["Value 1", "Value 2"]]
    assert table.attrs.get("header_rows") == 1


def test_pptx_parser_slides_tables_notes_and_media_warning():
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[1])
    slide.shapes.title.text = "Opening Slide"
    body = slide.placeholders[1]
    body.text_frame.text = "First bullet point"
    second = body.text_frame.add_paragraph()
    second.text = "Nested bullet point"
    second.level = 1
    table_shape = slide.shapes.add_table(2, 2, Inches(1), Inches(4), Inches(5), Inches(1.5))
    table = table_shape.table
    table.cell(0, 0).text = "Metric"
    table.cell(0, 1).text = "Value"
    table.cell(1, 0).text = "Revenue"
    table.cell(1, 1).text = "42"
    table.first_row = True
    slide.notes_slide.notes_text_frame.text = "Remember to mention the appendix."
    slide.shapes.add_picture(io.BytesIO(_png_bytes(text=None)), Inches(7), Inches(1), width=Inches(1))
    buffer = io.BytesIO()
    presentation.save(buffer)

    doc = parse_bytes(buffer.getvalue(), "deck.pptx")
    assert doc.format == "pptx"
    assert doc.default_export == "pptx"
    assert doc.metadata.page_count == 1
    assert doc.metadata.page_count_estimated is False
    assert doc.blocks[0].type == "heading" and doc.blocks[0].text == "Opening Slide"
    list_items = [block for block in doc.blocks if block.type == "list_item"]
    assert [item.text for item in list_items] == ["First bullet point", "Nested bullet point"]
    assert list_items[1].level == 2
    table_block = next(block for block in doc.blocks if block.type == "table")
    assert table_block.rows == [["Metric", "Value"], ["Revenue", "42"]]
    assert any(block.attrs.get("speaker_notes") for block in doc.blocks)
    assert any("picture" in warning.lower() for warning in doc.warnings)


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def _text_pdf() -> bytes:
    import pymupdf as fitz

    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 84), "Annual Report", fontsize=24, fontname="helv")
    page.insert_text(
        (72, 134),
        "This is the first paragraph of the report and it contains enough ordinary body text.",
        fontsize=11,
        fontname="helv",
    )
    page.insert_text(
        (72, 164),
        "A second paragraph follows with more useful details for the careful reader.",
        fontsize=11,
        fontname="helv",
    )
    data = document.tobytes()
    document.close()
    return data


def test_pdf_text_extraction_preserves_headings_and_paragraphs():
    doc = parse_bytes(_text_pdf(), "report.pdf")
    assert doc.format == "pdf"
    assert doc.default_export == "pdf"
    assert doc.metadata.page_count == 1
    assert doc.metadata.page_count_estimated is False
    headings = [block for block in doc.blocks if block.type == "heading"]
    paragraphs = [block for block in doc.blocks if block.type == "paragraph"]
    assert headings and headings[0].text == "Annual Report"
    assert any("first paragraph" in block.text for block in paragraphs)
    assert any("second paragraph" in block.text for block in paragraphs)
    assert all(block.attrs.get("page") == 1 for block in doc.blocks)


def test_pdf_scanned_page_uses_ocr_fallback(monkeypatch):
    import pymupdf as fitz

    document = fitz.open()
    page = document.new_page()
    page.insert_image(fitz.Rect(50, 50, 550, 350), stream=_png_bytes(text="scan"))
    data = document.tobytes()
    document.close()

    calls = []

    def fake_ocr(image):
        calls.append(image.size)
        return ["Scanned paragraph recovered by OCR."]

    monkeypatch.setattr("app.parsers.pdf.ocr_image_paragraphs", fake_ocr)
    doc = parse_bytes(data, "scan.pdf")
    assert calls, "OCR should have been invoked for the image-only page"
    assert any(block.text == "Scanned paragraph recovered by OCR." for block in doc.blocks)
    assert any("scanned" in warning.lower() for warning in doc.warnings)
    assert doc.metadata.page_count == 1


def test_pdf_ocr_unavailable_reports_clear_error(monkeypatch):
    import pymupdf as fitz

    document = fitz.open()
    page = document.new_page()
    page.insert_image(fitz.Rect(50, 50, 550, 350), stream=_png_bytes(text="scan"))
    data = document.tobytes()
    document.close()

    def unavailable(_image):
        raise OCRUnavailableError("No OCR engine installed.")

    monkeypatch.setattr("app.parsers.pdf.ocr_image_paragraphs", unavailable)
    with pytest.raises(ParserError, match="OCR"):
        parse_bytes(data, "scan.pdf")


# ---------------------------------------------------------------------------
# EPUB / RTF
# ---------------------------------------------------------------------------


def _epub_bytes(tmp_path: Path) -> bytes:
    from ebooklib import epub

    book = epub.EpubBook()
    book.set_identifier("glossaria-test-book")
    book.set_title("A Small EPUB")
    book.set_language("en")
    chapter = epub.EpubHtml(title="Chapter One", file_name="chap_01.xhtml", lang="en")
    chapter.content = (
        "<html><body><h1>Chapter One</h1><p>The first chapter has a paragraph.</p>"
        "<ul><li>Point one</li><li>Point two</li></ul></body></html>"
    )
    second = epub.EpubHtml(title="Chapter Two", file_name="chap_02.xhtml", lang="en")
    second.content = "<html><body><h2>Chapter Two</h2><p>More content arrives here.</p></body></html>"
    book.add_item(chapter)
    book.add_item(second)
    book.toc = (
        epub.Link("chap_01.xhtml", "Chapter One", "chap_01"),
        epub.Link("chap_02.xhtml", "Chapter Two", "chap_02"),
    )
    book.add_item(epub.EpubNcx())
    book.add_item(epub.EpubNav())
    book.spine = ["nav", chapter, second]
    path = tmp_path / "book.epub"
    epub.write_epub(str(path), book)
    return path.read_bytes()


def test_epub_parser_reads_spine_in_order(tmp_path: Path):
    doc = parse_bytes(_epub_bytes(tmp_path), "book.epub")
    assert doc.format == "epub"
    assert doc.title == "A Small EPUB"
    assert doc.default_export == "epub"
    texts = [block.text for block in doc.blocks]
    assert "Chapter One" in texts
    assert "The first chapter has a paragraph." in texts
    assert "Chapter Two" in texts
    assert "More content arrives here." in texts
    # Chapter One must appear before Chapter Two.
    assert texts.index("Chapter One") < texts.index("Chapter Two")
    assert any(block.type == "list_item" for block in doc.blocks)
    assert doc.metadata.block_count >= 5


def test_rtf_parser_returns_paragraphs_with_warning():
    rtf = (
        r"{\rtf1\ansi\deff0{\fonttbl{\f0 Arial;}}\f0\fs24 "
        r"Hello from an RTF document.\par This is a second paragraph.\par}"
    )
    doc = parse_bytes(rtf.encode("latin-1"), "letter.rtf")
    assert doc.format == "rtf"
    assert doc.default_export == "rtf"
    paragraphs = [block.text for block in doc.blocks if block.type == "paragraph"]
    assert any("Hello from an RTF document." in text for text in paragraphs)
    assert any("second paragraph" in text for text in paragraphs)
    assert any("RTF" in warning for warning in doc.warnings)


# ---------------------------------------------------------------------------
# Localization formats
# ---------------------------------------------------------------------------


def test_json_parser_flattens_string_leaves_with_paths():
    payload = {
        "title": "Hello",
        "count": 3,
        "enabled": True,
        "items": [{"name": "One"}, {"name": "", "note": "Keep me"}],
        "nested": {"label": "Save"},
    }
    raw = json.dumps(payload).encode()
    doc = parse_bytes(raw, "strings.json")
    assert doc.format == "json"
    assert doc.default_export == "json"
    key_values = [(block.key_path, block.text) for block in doc.blocks]
    assert ("title", "Hello") in key_values
    assert ("items[0].name", "One") in key_values
    assert ("items[1].note", "Keep me") in key_values
    assert ("nested.label", "Save") in key_values
    assert all(block.type == "key_value" for block in doc.blocks)
    assert len(doc.blocks) == 4  # empty string and non-string leaves are not blocks
    assert doc.source_data["kind"] == "json_tree"
    assert doc.source_data["tree"] == payload


def test_json_parser_reports_line_and_column_for_invalid_input():
    with pytest.raises(ParserError, match="line 3, column"):
        parse_bytes(b'{\n  "title": "Hello",\n  bad\n}', "broken.json")


def test_yaml_parser_handles_nested_data_and_empty_values():
    yaml_text = "title: Hola mundo\nsections:\n  - name: First section\n    description: ''\n  - name: Second section\n"
    doc = parse_bytes(yaml_text.encode(), "strings.yaml")
    assert doc.format == "yaml"
    assert doc.default_export == "yaml"
    texts = [block.text for block in doc.blocks]
    assert "Hola mundo" in texts
    assert "First section" in texts
    assert "Second section" in texts
    assert all(block.type == "key_value" for block in doc.blocks)
    assert doc.source_data["kind"] == "json_tree"
    assert doc.source_data["tree"]["sections"][0]["description"] == ""


def test_po_parser_includes_plurals_and_skips_obsolete_entries():
    po = (
        'msgid ""\nmsgstr ""\n'
        '"Project-Id-Version: Demo 1.0\\n"\n'
        '"Content-Type: text/plain; charset=UTF-8\\n"\n'
        '"Plural-Forms: nplurals=2; plural=(n != 1);\\n"\n\n'
        'msgid "Save"\nmsgstr ""\n\n'
        'msgctxt "menu"\nmsgid "Open"\nmsgstr ""\n\n'
        'msgid "One file"\nmsgid_plural "%d files"\nmsgstr[0] ""\nmsgstr[1] ""\n\n'
        '#, fuzzy\nmsgid "Fuzzy entry"\nmsgstr ""\n\n'
        '#~ msgid "Old entry"\n#~ msgstr "Ancienne entrée"\n'
    )
    doc = parse_bytes(po.encode(), "messages.po")
    assert doc.format == "po"
    assert doc.default_export == "po"
    texts = [block.text for block in doc.blocks]
    assert texts == ["Save", "Open", "One file", "%d files", "Fuzzy entry"]
    assert all(block.type == "key_value" for block in doc.blocks)
    assert doc.blocks[1].key_path == "menu :: msgid"
    assert doc.blocks[2].attrs["po_field"] == "msgid"
    assert doc.blocks[3].attrs["po_field"] == "msgid_plural"
    assert any("obsolete" in warning.lower() for warning in doc.warnings)
    assert len(doc.source_data["entries"]) == 4
    assert "Plural-Forms" in doc.source_data["header"]


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------


def test_image_parser_uses_ocr_and_returns_paragraph_blocks(monkeypatch):
    monkeypatch.setattr(
        "app.parsers.images.ocr_image_paragraphs",
        lambda image: ["First recognized line.", "Second recognized paragraph."],
    )
    doc = parse_bytes(_png_bytes(), "scan.png")
    assert doc.format == "image"
    assert doc.default_export == "image"
    assert [block.text for block in doc.blocks] == [
        "First recognized line.",
        "Second recognized paragraph.",
    ]
    assert all(block.type == "paragraph" for block in doc.blocks)
    assert not any("OCR" in warning for warning in doc.warnings)
    assert doc.metadata.page_count == 1
    assert doc.detected_language == "en"
    assert doc.detected_language_confidence is not None


def test_image_parser_auto_detects_spanish_from_ocr(monkeypatch):
    monkeypatch.setattr(
        "app.parsers.images.ocr_image_paragraphs",
        lambda image: [
            "Esta es una oración escrita en español para comprobar la detección automática de idioma."
        ],
    )
    doc = parse_bytes(_png_bytes(), "scan-es.png")
    assert doc.detected_language == "es"
    assert doc.detected_language_confidence is not None
    assert 0 < doc.detected_language_confidence <= 1


def test_image_parser_surfaces_ocr_errors(monkeypatch):
    def unavailable(_image):
        raise OCRUnavailableError("OCR engine missing")

    monkeypatch.setattr("app.parsers.images.ocr_image_paragraphs", unavailable)
    with pytest.raises(ParserError, match="OCR"):
        parse_bytes(_png_bytes(), "scan.png")
    with pytest.raises(ParserError):
        parse_bytes(b"not an image", "scan.png")


def test_pdf_parallel_ocr_preserves_page_order_and_reports_progress(monkeypatch):
    import pymupdf as fitz
    from app.parsers import pdf as pdf_mod

    # Build a 4-page mixed PDF: page 1 native text, pages 2-4 scanned image-only.
    document = fitz.open()
    p1 = document.new_page()
    p1.insert_text((72, 84), "Native text page with enough characters to skip OCR.", fontsize=14, fontname="helv")
    for idx in range(3):
        p = document.new_page()
        p.insert_image(fitz.Rect(50, 50, 550, 350), stream=_png_bytes(text=f"scan-{idx}"))
    data = document.tobytes()
    document.close()

    def fake_parallel(pages, *, on_page_done=None, cancel_event=None):
        # Complete pages out of order to verify deterministic page assembly.
        out = {}
        reversed_pages = list(reversed(pages))
        total = len(reversed_pages)
        for done, (page_no, _img) in enumerate(reversed_pages, start=1):
            out[page_no] = ([f"OCR text from page {page_no}."], None)
            if on_page_done is not None:
                on_page_done(page_no, done, total)
        return out

    monkeypatch.setattr("app.parsers.pdf.ocr_image_paragraphs", pdf_mod._DEFAULT_OCR_IMAGE_PARAGRAPHS)
    monkeypatch.setattr("app.parsers.pdf.ocr_images_paragraphs_parallel", fake_parallel)

    events = []
    doc = parse_bytes(data, "mixed.pdf", progress_cb=events.append)

    assert doc.metadata.page_count == 4
    assert doc.source_data["ocr_pages"] == [2, 3, 4]
    page_numbers = [block.attrs.get("page") for block in doc.blocks]
    assert page_numbers == [1, 2, 3, 4]
    assert doc.blocks[1].text == "OCR text from page 2."
    assert doc.blocks[2].text == "OCR text from page 3."
    assert doc.blocks[3].text == "OCR text from page 4."

    ocr_events = [e for e in events if e.get("stage") == "ocr"]
    assert len(ocr_events) == 4  # initial 0/3 + 3 per-page completions
    assert [e.get("ocr_completed") for e in ocr_events] == [0, 1, 2, 3]
    percents = [e["percent"] for e in events]
    assert percents == sorted(percents)


def test_crop_whitespace_array_trims_margins():
    import numpy as np
    from app.parsers.ocr import _crop_whitespace_array

    canvas = np.full((600, 400, 3), 255, dtype=np.uint8)
    canvas[200:300, 120:260] = 20  # dark text region in center
    cropped, off_x, off_y = _crop_whitespace_array(canvas)
    assert cropped.shape[0] < canvas.shape[0]
    assert cropped.shape[1] < canvas.shape[1]
    assert off_x > 0 and off_y > 0
