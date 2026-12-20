"""Round-trip tests for source retention and layout-preserving export."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import httpx
import pytest
from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from docx.shared import Inches, Pt, RGBColor
from fastapi.testclient import TestClient
from PIL import Image

from app.exporters import export_document
from app.exporters.archive import open_archive
from app.exporters.base import ExporterError
from app.main import create_app
from app.parsers import parse_bytes
from app.services.history import HistoryStore
from app.services.jobs import initial_output_blocks
from app.translators import providers as providers_module
from app.translators.providers import ProviderStore


def _png_bytes(width: int = 80, height: int = 40, color: str = "red") -> bytes:
    image = Image.new("RGB", (width, height), color)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def translate(doc, prefix: str = "FR: "):
    output = initial_output_blocks(doc.blocks)
    for index, block in enumerate(output):
        if block.status != "pending":
            continue
        if block.type == "table":
            block.rows = [
                [f"{prefix}{cell}" if cell.strip() else "" for cell in row]
                for row in (doc.blocks[index].rows or [])
            ]
        else:
            lines = [line.strip() for line in (doc.blocks[index].text or "").split("\n")]
            block.text = prefix + "\n".join(lines)
        block.status = "done"
        block.error = None
    return output


# ---------------------------------------------------------------------------
# TXT
# ---------------------------------------------------------------------------


def test_txt_in_place_export_preserves_blank_lines_and_indentation():
    source = (
        "First paragraph line one.\n"
        "\n"
        "  Indented paragraph.\n"
        "\n"
        "- Bullet one\n"
        "- Bullet two\n"
        "\n"
        "1. Ordered one\n"
    ).encode("utf-8")
    document = parse_bytes(source, "notes.txt")
    output = export_document("txt", document, translate(document), source_bytes=source)[0]
    assert output.decode("utf-8") == (
        "FR: First paragraph line one.\n"
        "\n"
        "  FR: Indented paragraph.\n"
        "\n"
        "- FR: Bullet one\n"
        "- FR: Bullet two\n"
        "\n"
        "1. FR: Ordered one\n"
    )


def test_partial_txt_export_keeps_untranslated_blocks_in_place():
    source = b"First paragraph.\n\nSecond paragraph.\n"
    document = parse_bytes(source, "notes.txt")
    output_blocks = translate(document)
    output_blocks[1].status = "pending"
    output_blocks[1].text = ""
    output = export_document("txt", document, output_blocks, source_bytes=source)[0]
    assert output == b"FR: First paragraph.\n\nSecond paragraph.\n"


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------


def _docx_fixture() -> bytes:
    document = DocxDocument()
    document.add_heading("Document Title", level=1)
    paragraph = document.add_paragraph()
    paragraph.add_run("Hello ")
    bold = paragraph.add_run("bold")
    bold.bold = True
    bold.font.color.rgb = RGBColor(0xAA, 0x22, 0x11)
    paragraph.add_run(" and ")
    italic = paragraph.add_run("italic")
    italic.italic = True
    italic.underline = True
    italic.font.size = Pt(14)
    table = document.add_table(rows=2, cols=2)
    table.style = "Table Grid"
    table.cell(0, 0).text = "Name"
    table.cell(0, 1).text = "Role"
    table.cell(1, 0).text = "Ada"
    table.cell(1, 1).text = "Engineer"
    document.add_picture(io.BytesIO(_png_bytes()), width=Inches(1))
    section = document.sections[0]
    section.header.paragraphs[0].text = "Header text"
    section.footer.paragraphs[0].text = "Footer text"
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def test_docx_in_place_export_keeps_images_styles_tables_and_headers():
    source = _docx_fixture()
    document = parse_bytes(source, "report.docx")
    assert document.format == "docx"
    output = export_document("docx", document, translate(document), source_bytes=source)[0]
    assert output[:2] == b"PK"

    original = DocxDocument(io.BytesIO(source))
    result = DocxDocument(io.BytesIO(output))
    assert len(result.inline_shapes) == len(original.inline_shapes) == 1
    assert len(result.tables) == 1
    assert result.tables[0].style.name == "Table Grid"
    assert [[cell.text for cell in row.cells] for row in result.tables[0].rows] == [
        ["FR: Name", "FR: Role"],
        ["FR: Ada", "FR: Engineer"],
    ]
    assert [p.text for p in result.paragraphs if p.text.startswith("FR: Document Title")]
    translated_paragraph = next(
        p for p in result.paragraphs if p.text.startswith("FR: Hello bold and italic")
    )
    assert translated_paragraph.text == "FR: Hello bold and italic"
    assert any(run.bold for run in translated_paragraph.runs)
    assert any(run.italic for run in translated_paragraph.runs)
    assert any(run.underline for run in translated_paragraph.runs)
    assert any(run.font.color.rgb == RGBColor(0xAA, 0x22, 0x11) for run in translated_paragraph.runs)
    assert any(run.font.size == Pt(14) for run in translated_paragraph.runs)
    assert result.sections[0].header.paragraphs[0].text == "FR: Header text"
    assert result.sections[0].footer.paragraphs[0].text == "FR: Footer text"
    assert result.sections[0].page_width == original.sections[0].page_width
    assert result.sections[0].left_margin == original.sections[0].left_margin


# ---------------------------------------------------------------------------
# EPUB
# ---------------------------------------------------------------------------


def _epub_fixture() -> bytes:
    container = (
        '<?xml version="1.0"?><container version="1.0" '
        'xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles>'
        '<rootfile full-path="OEBPS/content.opf" '
        'media-type="application/oebps-package+xml"/></rootfiles></container>'
    )
    opf = (
        '<?xml version="1.0" encoding="UTF-8"?><package '
        'xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        '<dc:identifier id="id">x</dc:identifier><dc:title>Test Book</dc:title>'
        '<dc:language>en</dc:language></metadata><manifest>'
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        '<item id="ch1" href="ch1.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="ch2" href="ch2.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="css" href="style.css" media-type="text/css"/>'
        '<item id="img" href="pic.png" media-type="image/png"/>'
        '<item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>'
        '</manifest><spine toc="ncx"><itemref idref="nav"/><itemref idref="ch1"/>'
        '<itemref idref="ch2"/></spine></package>'
    )
    nav = (
        '<?xml version="1.0" encoding="UTF-8"?><html '
        'xmlns="http://www.w3.org/1999/xhtml"><head><title>Contents</title></head>'
        '<body><nav epub:type="toc" xmlns:epub="http://www.idpf.org/2007/ops">'
        '<ol><li><a href="ch1.xhtml">Chapter One</a></li>'
        '<li><a href="ch2.xhtml">Chapter Two</a></li></ol></nav></body></html>'
    )
    chapter_one = (
        '<?xml version="1.0" encoding="UTF-8"?><html '
        'xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter One</title>'
        '<link rel="stylesheet" href="style.css"/></head><body>'
        '<h1>Chapter One</h1><p>Hello <em>world</em> and <strong>friends</strong> with '
        '<a href="ch2.xhtml">a link</a>.</p>'
        '<p>The first chapter has a paragraph.</p>'
        '<img src="pic.png" alt="A picture"/></body></html>'
    )
    chapter_two = (
        '<?xml version="1.0" encoding="UTF-8"?><html '
        'xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter Two</title></head>'
        '<body><h2>Chapter Two</h2><p>More content arrives here.</p></body></html>'
    )
    ncx = (
        '<?xml version="1.0" encoding="UTF-8"?><ncx '
        'xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">'
        '<head><meta name="dtb:uid" content="x"/></head>'
        '<docTitle><text>Test Book</text></docTitle><navMap>'
        '<navPoint id="n1" playOrder="1"><navLabel><text>Chapter One</text></navLabel>'
        '<content src="ch1.xhtml"/></navPoint>'
        '<navPoint id="n2" playOrder="2"><navLabel><text>Chapter Two</text></navLabel>'
        '<content src="ch2.xhtml"/></navPoint></navMap></ncx>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        mimetype = zipfile.ZipInfo("mimetype")
        mimetype.compress_type = zipfile.ZIP_STORED
        archive.writestr(mimetype, "application/epub+zip")
        archive.writestr("META-INF/container.xml", container)
        archive.writestr("OEBPS/content.opf", opf)
        archive.writestr("OEBPS/nav.xhtml", nav)
        archive.writestr("OEBPS/ch1.xhtml", chapter_one)
        archive.writestr("OEBPS/ch2.xhtml", chapter_two)
        archive.writestr("OEBPS/toc.ncx", ncx)
        archive.writestr("OEBPS/style.css", "p { color: red; }")
        archive.writestr("OEBPS/pic.png", _png_bytes(20, 20, "blue"))
    return buffer.getvalue()


def test_epub_in_place_export_keeps_package_markup_nav_and_assets():
    source = _epub_fixture()
    document = parse_bytes(source, "book.epub")
    assert document.format == "epub" and document.default_export == "epub"
    output = export_document("epub", document, translate(document), source_bytes=source)[0]
    with zipfile.ZipFile(io.BytesIO(output)) as archive:
        first = archive.infolist()[0]
        assert first.filename == "mimetype"
        assert first.compress_type == zipfile.ZIP_STORED
        assert archive.read("mimetype") == b"application/epub+zip"
        assert archive.read("OEBPS/style.css") == b"p { color: red; }"
        assert archive.read("OEBPS/pic.png") == _png_bytes(20, 20, "blue")
        chapter = BeautifulSoup(archive.read("OEBPS/ch1.xhtml"), "lxml")
        assert chapter.find("em") is not None
        assert chapter.find("strong") is not None
        assert chapter.find("a", href="ch2.xhtml") is not None
        assert chapter.find("img")["alt"] == "FR: A picture"
        assert "FR: Chapter One" in chapter.get_text()
        assert "FR: The first chapter has a paragraph." in chapter.get_text()
        nav = BeautifulSoup(archive.read("OEBPS/nav.xhtml"), "lxml")
        assert "FR: Chapter One" in nav.get_text()
        ncx = archive.read("OEBPS/toc.ncx").decode("utf-8")
        assert "FR: Chapter One" in ncx and "FR: Chapter Two" in ncx
    from ebooklib import epub

    book = epub.read_epub(io.BytesIO(output))
    assert book.get_metadata("DC", "title")[0][0] == "Test Book"


# ---------------------------------------------------------------------------
# PDF
# ---------------------------------------------------------------------------


def _pdf_fixture() -> bytes:
    import pymupdf as fitz

    document = fitz.open()
    page = document.new_page(width=595, height=842)
    page.draw_rect(fitz.Rect(40, 40, 300, 120), color=None, fill=(0.8, 0.9, 1))
    page.insert_image(fitz.Rect(350, 40, 500, 140), stream=_png_bytes())
    page.insert_text((72, 84), "Annual Report", fontsize=24, fontname="helv")
    page.insert_text(
        (72, 140),
        "This is the first paragraph of the report and it contains enough ordinary body text.",
        fontsize=11,
        fontname="helv",
    )
    page.insert_text(
        (72, 170),
        "A second paragraph follows with more useful details for the careful reader.",
        fontsize=11,
        fontname="helv",
    )
    page.draw_line((50, 200), (500, 200), width=1)
    data = document.tobytes()
    document.close()
    return data


def test_pdf_in_place_export_keeps_pages_images_vectors_and_unicode():
    import pymupdf as fitz

    source = _pdf_fixture()
    document = parse_bytes(source, "report.pdf")
    assert document.format == "pdf" and document.default_export == "pdf"
    output_blocks = translate(document)
    output_blocks[0].text = "Rapport annuel — 日本語"
    output_blocks[1].text = "Traduction du premier paragraphe avec assez de texte pour rester lisible."
    output_blocks[2].text = "Deuxième paragraphe traduit."
    output = export_document("pdf", document, output_blocks, source_bytes=source)[0]
    assert output.startswith(b"%PDF-")

    original = fitz.open(stream=source, filetype="pdf")
    result = fitz.open(stream=output, filetype="pdf")
    try:
        assert result.page_count == original.page_count == 1
        assert result[0].rect == original[0].rect
        assert len(result[0].get_images(full=True)) == len(original[0].get_images(full=True))
        assert len(result[0].get_drawings()) == len(original[0].get_drawings())
        text = " ".join(result[0].get_text("text").split())
        assert "Rapport annuel — 日本語" in text
        assert "Traduction du premier paragraphe" in text
        assert "Deuxième paragraphe traduit." in text
        assert "Annual Report" not in text
        assert "This is the first paragraph of the report" not in text
        # The redaction leaves the original background rectangle untouched.
        before = original[0].get_pixmap(dpi=72).pixel(60, 60)
        after = result[0].get_pixmap(dpi=72).pixel(60, 60)
        assert before == after
    finally:
        original.close()
        result.close()


# ---------------------------------------------------------------------------
# Additional formats
# ---------------------------------------------------------------------------


def test_image_export_keeps_the_original_format_and_dimensions(monkeypatch):
    source = _png_bytes(300, 100, "white")
    monkeypatch.setattr(
        "app.parsers.images.ocr_image_paragraphs",
        lambda image: ["Hello world."],
    )
    document = parse_bytes(source, "scan.png")
    monkeypatch.setattr(
        "app.parsers.ocr.ocr_image_paragraph_boxes",
        lambda image: [("Hello world.", (10.0, 10.0, 250.0, 60.0))],
    )
    data, extension, media_type = export_document(
        "image",
        document,
        translate(document),
        source_bytes=source,
    )
    assert extension == "png"
    assert media_type == "image/png"
    result = Image.open(io.BytesIO(data))
    assert result.format == "PNG"
    assert result.size == (300, 100)
    assert result.tobytes() != Image.open(io.BytesIO(source)).tobytes()


def test_archive_guards_reject_path_traversal_and_zip_bombs():
    traversal = io.BytesIO()
    with zipfile.ZipFile(traversal, "w") as archive:
        archive.writestr("../outside.txt", "bad")
    with pytest.raises(ExporterError, match="unsafe member path"):
        open_archive(traversal.getvalue())

    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("empty.bin", b"\0" * (2 * 1024 * 1024))
    with pytest.raises(ExporterError, match="archive bomb"):
        open_archive(bomb.getvalue())


# ---------------------------------------------------------------------------
# Source retention / job-based export
# ---------------------------------------------------------------------------


class _MockProvider:
    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "deepseek-chat"}]})
        payload = json.loads(request.content or b"{}")
        messages = payload.get("messages") or []
        user = json.loads(messages[-1]["content"])
        translations = []
        for unit in user.get("units", []):
            if "rows" in unit:
                translations.append(
                    {
                        "id": unit["id"],
                        "rows": [
                            [f"FR: {cell}" if cell.strip() else "" for cell in row]
                            for row in unit["rows"]
                        ],
                    }
                )
            else:
                translations.append({"id": unit["id"], "text": f"FR: {unit['text']}"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"translations": translations}),
                        },
                        "finish_reason": "stop",
                    }
                ]
            },
        )


def read_events(client: TestClient, job_id: str) -> list[dict]:
    events: list[dict] = []
    with client.stream("GET", f"/api/jobs/{job_id}/events?after=0") as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            events.append(event)
            if event.get("type") == "done":
                break
    assert events and events[-1]["type"] == "done"
    return events


def test_uploaded_source_is_retained_deleted_and_used_for_job_export(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        providers_module,
        "_transport_override",
        httpx.MockTransport(_MockProvider()),
    )
    history = HistoryStore(tmp_path / "glossaria.sqlite3")
    providers = ProviderStore(tmp_path / "config.json", env={"DEEPSEEK_API_KEY": "sk-test"})
    app = create_app(history, providers)
    source = _docx_fixture()
    with TestClient(app) as client:
        parsed = client.post(
            "/api/parse",
            files={
                "file": (
                    "report.docx",
                    source,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert parsed.status_code == 200, parsed.text
        document = parsed.json()
        staged_id = document["source_id"]
        assert staged_id
        staged_path = tmp_path / "sources" / "staged" / staged_id
        assert staged_path.exists()

        job_response = client.post(
            "/api/jobs",
            json={
                "document": document,
                "settings": {
                    "provider": "deepseek",
                    "target_language": "fr",
                    "source_language": "auto",
                    "style": "natural",
                    "glossary": [],
                },
            },
        )
        assert job_response.status_code == 200, job_response.text
        job_id = job_response.json()["job_id"]
        stored_path = tmp_path / "sources" / "jobs" / job_id
        assert stored_path.exists()
        assert not staged_path.exists()

        events = read_events(client, job_id)
        assert events[-1]["status"] == "completed"
        record = client.get(f"/api/history/{job_id}").json()
        assert record["document"]["source_id"] == job_id

        exported = client.post("/api/export", json={"format": "docx", "job_id": job_id})
        assert exported.status_code == 200, exported.text
        result = DocxDocument(io.BytesIO(exported.content))
        assert any(p.text == "FR: Document Title" for p in result.paragraphs)
        assert result.sections[0].header.paragraphs[0].text == "FR: Header text"

        deleted = client.delete(f"/api/history/{job_id}")
        assert deleted.status_code == 200
        assert not stored_path.exists()


def test_scanned_pdf_export_contains_recognized_translated_text(monkeypatch):
    import pymupdf as fitz

    with fitz.open() as pdf:
        page = pdf.new_page()
        page.insert_image(fitz.Rect(50, 50, 500, 300), stream=_png_bytes())
        source = pdf.tobytes()
    monkeypatch.setattr("app.parsers.pdf.ocr_image_paragraphs", lambda image: ["Scanned source text."])
    document = parse_bytes(source, "scan.pdf")
    output = translate(document)
    output[0].text = "Texte numérisé traduit."
    notices = []
    data, _, _ = export_document("pdf", document, output, source_bytes=source, notices=notices)
    with fitz.open(stream=data, filetype="pdf") as result:
        text = " ".join(page.get_text() for page in result)
    assert "Texte numérisé traduit." in text
    assert notices and "rebuilt" in notices[0]


def test_pdf_export_reflows_an_oversized_translation_instead_of_clipping():
    import pymupdf as fitz

    source = _pdf_fixture()
    document = parse_bytes(source, "report.pdf")
    output = translate(document)
    output[0].text = "A much longer translated heading. " * 100 + "End of translation."
    notices = []
    data, _, _ = export_document("pdf", document, output, source_bytes=source, notices=notices)
    with fitz.open(stream=data, filetype="pdf") as result:
        text = " ".join(" ".join(page.get_text().split()) for page in result)
    assert "End of translation." in text
    assert notices
