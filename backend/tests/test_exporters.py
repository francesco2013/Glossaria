"""Unit tests for all structure-preserving exporters."""

from __future__ import annotations

import csv
import io
import json

import pytest
from docx import Document as DocxDocument
from openpyxl import load_workbook

from app.exporters import ExporterError, available_exporters, export_document
from app.models import Block, OutputBlock
from app.parsers import parse_bytes
from app.parsers.base import RawParse, finalize_document
from app.services.jobs import initial_output_blocks


# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def make_document(blocks: list[Block], *, format_key: str = "md", title: str = "Test Document",
                  source_data: dict | None = None) -> object:
    raw = RawParse(blocks=blocks, title=title, warnings=[], source_data=source_data)
    return finalize_document(raw, format_key=format_key, filename=f"sample.{format_key}")


def rich_document() -> object:
    return make_document(
        [
            Block(id="", type="heading", text="Title", level=1),
            Block(id="", type="paragraph", text="Body paragraph."),
            Block(id="", type="list_item", text="First point", ordered=False, level=1),
            Block(id="", type="list_item", text="Step one", ordered=True, level=1),
            Block(id="", type="list_item", text="Step two", ordered=True, level=1),
            Block(id="", type="quote", text="A quote."),
            Block(id="", type="table", rows=[["Name", "Note"], ["Ada", "Line one\nLine two"]], attrs={"header_rows": 1}),
            Block(id="", type="code", text="print('x')", translatable=False, attrs={"language": "python"}),
            Block(id="", type="subtitle", text="Hello", start="00:00:01.000", end="00:00:02.500"),
            Block(id="", type="key_value", text="Save", key_path="button.save"),
            Block(id="", type="caption", text="Figure caption."),
        ]
    )


RICH_TRANSLATIONS = {
    0: "Título",
    1: "Párrafo del cuerpo.",
    2: "Primero",
    3: "Paso uno",
    4: "Paso dos",
    5: "Una cita.",
    8: "Hola",
    9: "Guardar",
    10: "Leyenda de figura.",
}
RICH_ROWS = {6: [["Nombre", "Nota"], ["Ada", "Línea uno\nLínea dos"]]}


def translate(doc, text_map: dict[int, str] | None = None,
              rows_map: dict[int, list[list[str]]] | None = None) -> list[OutputBlock]:
    blocks = initial_output_blocks(doc.blocks)
    for index, block in enumerate(blocks):
        if block.status != "pending":
            continue
        if block.type == "table":
            rows = (rows_map or {}).get(index)
            if rows is None:
                rows = [
                    [f"T({cell})" if cell.strip() else "" for cell in row]
                    for row in (doc.blocks[index].rows or [])
                ]
            block.rows = rows
        else:
            block.text = (text_map or {}).get(index, f"T({doc.blocks[index].text})")
        block.status = "done"
        block.error = None
    return blocks


def rich_translated():
    doc = rich_document()
    return doc, translate(doc, RICH_TRANSLATIONS, RICH_ROWS)


# ---------------------------------------------------------------------------
# Export validation
# ---------------------------------------------------------------------------


def test_registry_lists_every_required_export_format():
    assert set(available_exporters()) == {
        "docx", "odt", "pptx", "pdf", "epub", "md", "txt", "html", "json",
        "yaml", "po", "rtf", "image", "srt", "vtt", "xlsx", "csv",
    }


def test_partial_translations_export_with_original_text_for_unfinished_blocks():
    doc = rich_document()
    partial = initial_output_blocks(doc.blocks)
    partial[0].status = "done"
    partial[0].text = "Título"
    data, ext, media = export_document("md", doc, partial, title="Test", target_language="fr")
    text = data.decode("utf-8")
    assert ext == "md" and media.startswith("text/markdown")
    assert "# Título" in text
    assert "Body paragraph." in text
    assert "First point" in text
    # Code blocks are kept, not pending, so they do not block export once the rest is done.
    outputs = translate(doc, RICH_TRANSLATIONS, RICH_ROWS)
    assert outputs[7].status == "kept"
    data, ext, media = export_document("md", doc, outputs, title="Test", target_language="fr")
    assert data and ext == "md" and media.startswith("text/markdown")


def test_mismatched_structure_and_unknown_formats_are_rejected():
    doc, outputs = rich_translated()
    with pytest.raises(ExporterError, match="does not match"):
        export_document("md", doc, outputs[:-1], title="Test", target_language="fr")
    changed = [block.model_copy(deep=True) for block in outputs]
    changed[0].type = "paragraph"
    with pytest.raises(ExporterError, match="does not match"):
        export_document("md", doc, changed, title="Test", target_language="fr")
    with pytest.raises(ExporterError, match="Unsupported export format"):
        export_document("not-a-format", doc, outputs, title="Test", target_language="fr")


# ---------------------------------------------------------------------------
# Markdown / TXT
# ---------------------------------------------------------------------------


def test_markdown_export_preserves_structure_and_timestamps():
    doc, outputs = rich_translated()
    data, ext, _ = export_document("md", doc, outputs, title="Test Document", target_language="fr")
    assert ext == "md"
    expected = (
        "# Título\n\n"
        "Párrafo del cuerpo.\n\n"
        "- Primero\n"
        "1. Paso uno\n"
        "2. Paso dos\n\n"
        "> Una cita.\n\n"
        "| Nombre | Nota |\n"
        "| --- | --- |\n"
        "| Ada | Línea uno<br>Línea dos |\n\n"
        "```python\n"
        "print('x')\n"
        "```\n\n"
        "> `00:00:01.000 --> 00:00:02.500`\n"
        ">\n"
        "> Hola\n\n"
        "`button.save`: Guardar\n\n"
        "*Leyenda de figura.*\n"
    )
    assert data.decode("utf-8") == expected


def test_markdown_table_cells_escape_pipes_and_newlines():
    doc = make_document(
        [
            Block(id="", type="table", rows=[["A|B", "C"], ["x\ny", "z"]], attrs={"header_rows": 1}),
        ]
    )
    outputs = translate(doc, rows_map={0: [["A|B", "C"], ["x\ny", "z"]]})
    text = export_document("md", doc, outputs, target_language="fr")[0].decode()
    assert r"| A\|B | C |" in text
    assert r"| x<br>y | z |" in text


def test_txt_export_keeps_text_lists_code_and_timestamps():
    doc, outputs = rich_translated()
    data, ext, media = export_document("txt", doc, outputs, title="Test Document", target_language="fr")
    text = data.decode("utf-8")
    assert ext == "txt" and media.startswith("text/plain")
    assert "Título" in text
    assert "Párrafo del cuerpo." in text
    assert "• Primero" in text
    assert "1. Paso uno" in text and "2. Paso dos" in text
    assert "Una cita." in text
    assert "Nombre | Nota" in text and "Ada | Línea uno" in text
    assert "print('x')" in text
    assert "[00:00:01.000 --> 00:00:02.500] Hola" in text
    assert "button.save: Guardar" in text
    assert "#" not in text  # plain text, no markdown heading markers
    # Consecutive list items share a line break, while sections are separated by a blank line.
    assert "- " not in text
    assert "Título\n\nPárrafo del cuerpo." in text
    assert "• Primero\n1. Paso uno\n2. Paso dos\n\n" in text


# ---------------------------------------------------------------------------
# HTML / PDF
# ---------------------------------------------------------------------------


def test_html_export_is_semantic_escaped_and_self_contained():
    doc, outputs = rich_translated()
    data = export_document("html", doc, outputs, title="Título <Test>", target_language="fr")[0].decode()
    assert '<html lang="fr">' in data
    assert "<title>Título &lt;Test&gt;</title>" in data
    assert "<h1>Título</h1>" in data
    assert "<p>Párrafo del cuerpo.</p>" in data
    assert '<div class="list-block" role="list">' in data
    assert '<span class="list-marker">•</span>' in data
    assert '<span class="list-marker">1.</span>' in data
    assert "<blockquote><p>Una cita.</p></blockquote>" in data
    assert "<thead>" in data and '<th scope="col">Nombre</th>' in data
    assert '<pre><code class="language-python">print(\'x\')</code></pre>' in data
    assert '<div class="cue"><span class="cue-time">00:00:01.000 --&gt; 00:00:02.500</span>' in data
    assert "Hola" in data
    assert '<span class="kv-key">button.save</span>' in data
    assert '<p class="caption">Leyenda de figura.</p>' in data
    assert "<!DOCTYPE html>" in data
    assert "http://" not in data.split("<body>", 1)[0]  # no external stylesheet/font URLs
    # Escaping: markup in translated content is escaped, not executed.
    doc2 = make_document([Block(id="", type="paragraph", text="<script>alert(1)</script> & more")])
    out2 = translate(doc2, {0: '<script>alert("x")</script> & more'})
    html2 = export_document("html", doc2, out2, target_language="en")[0].decode()
    assert '&lt;script&gt;alert("x")&lt;/script&gt; &amp; more' in html2
    assert '<script>alert("x")</script>' not in html2


def test_html_export_respects_rtl_target_languages():
    doc, outputs = rich_translated()
    html = export_document("html", doc, outputs, title="Test", target_language="ar")[0].decode()
    assert '<html lang="ar" dir="rtl">' in html
    assert '[dir="rtl"] th, [dir="rtl"] td' in html


def test_pdf_export_generates_a_real_pdf_with_translated_text():
    import pymupdf as fitz

    doc, outputs = rich_translated()
    data, ext, media = export_document("pdf", doc, outputs, title="Test Document", target_language="fr")
    assert ext == "pdf" and media == "application/pdf"
    assert data.startswith(b"%PDF-")
    assert len(data) > 4000
    pdf = fitz.open(stream=data, filetype="pdf")
    try:
        text = "\n".join(page.get_text("text") for page in pdf)
    finally:
        pdf.close()
    assert "Título" in text
    assert "Paso uno" in text
    assert "print('x')" in text
    assert "Hola" in text
    assert "button.save" in text


# ---------------------------------------------------------------------------
# DOCX
# ---------------------------------------------------------------------------


def test_docx_export_roundtrips_headings_lists_tables_and_code():
    doc, outputs = rich_translated()
    data, ext, _ = export_document("docx", doc, outputs, title="Test Document", target_language="fr")
    assert ext == "docx" and data[:2] == b"PK"
    word = DocxDocument(io.BytesIO(data))
    assert word.core_properties.title == "Test Document"
    paragraph_texts = [paragraph.text for paragraph in word.paragraphs]
    assert "Título" in paragraph_texts
    assert "Párrafo del cuerpo." in paragraph_texts
    assert any(text.startswith("•\tPrimero") for text in paragraph_texts)
    assert "1.\tPaso uno" in paragraph_texts
    assert "2.\tPaso dos" in paragraph_texts
    assert "Una cita." in paragraph_texts
    assert any("00:00:01.000 --> 00:00:02.500" in text and "Hola" in text for text in paragraph_texts)
    assert any("button.save" in text and "Guardar" in text for text in paragraph_texts)
    # Heading uses a real Word heading style.
    heading = next(p for p in word.paragraphs if p.text == "Título")
    assert heading.style.name == "Heading 1"
    # Tables preserve the grid.
    assert len(word.tables) == 1
    table = word.tables[0]
    assert table.cell(0, 0).text == "Nombre"
    assert table.cell(0, 1).text == "Nota"
    assert table.cell(1, 0).text == "Ada"
    assert table.cell(1, 1).text == "Línea uno\nLínea dos"
    # Code is kept in a monospace font.
    code_paragraph = next(p for p in word.paragraphs if "print('x')" in p.text)
    code_runs = [run for run in code_paragraph.runs if "print('x')" in run.text]
    assert code_runs and code_runs[0].font.name == "Consolas"
    caption = next(p for p in word.paragraphs if p.text == "Leyenda de figura.")
    assert caption.style.name == "Caption"


def test_docx_export_handles_an_empty_cell_grid_without_losing_it():
    doc = make_document(
        [
            Block(id="", type="table", rows=[["", "B"], ["A", ""]], attrs={"header_rows": 0}),
        ]
    )
    outputs = translate(doc, rows_map={0: [["", "B"], ["A", ""]]})
    data = export_document("docx", doc, outputs, target_language="en")[0]
    word = DocxDocument(io.BytesIO(data))
    assert len(word.tables) == 1
    assert word.tables[0].cell(0, 0).text == ""
    assert word.tables[0].cell(1, 0).text == "A"


# ---------------------------------------------------------------------------
# XLSX / CSV
# ---------------------------------------------------------------------------


def test_xlsx_export_writes_one_sheet_per_table_for_spreadsheets():
    doc = make_document(
        [
            Block(id="", type="table", rows=[["Name", "Score"], ["Ada", "10"]], attrs={"sheet_name": "People", "header_rows": 1}),
            Block(id="", type="table", rows=[["Total", "42"]], attrs={"sheet_name": "Bad/Name:?", "header_rows": 1}),
        ],
        format_key="xlsx",
    )
    outputs = translate(
        doc,
        rows_map={
            0: [["Nombre", "Puntos"], ["Ada", "10"]],
            1: [["Total", "42"]],
        },
    )
    data, ext, media = export_document("xlsx", doc, outputs, title="Book", target_language="es")
    assert ext == "xlsx" and media.startswith("application/vnd.openxmlformats")
    workbook = load_workbook(io.BytesIO(data))
    assert workbook.sheetnames == ["People", "Bad Name"]  # invalid sheet characters are removed
    ws = workbook["People"]
    assert ws["A1"].value == "Nombre" and ws["B1"].value == "Puntos"
    assert ws["A2"].value == "Ada" and ws["B2"].value == "10"
    assert ws["A1"].font.bold is True
    assert ws.freeze_panes == "A2"
    assert workbook["Bad Name"]["A1"].value == "Total"


def test_xlsx_export_of_a_mixed_document_keeps_text_tables_and_code_in_order():
    doc, outputs = rich_translated()
    data = export_document("xlsx", doc, outputs, title="Document", target_language="fr")[0]
    workbook = load_workbook(io.BytesIO(data))
    assert workbook.sheetnames == ["Document"]
    ws = workbook["Document"]
    values = [cell for row in ws.iter_rows(values_only=True) for cell in row if cell is not None]
    assert "Título" in values
    assert "Párrafo del cuerpo." in values
    assert "Paso uno" in values
    assert "print('x')" in values
    assert "Nombre" in values and "Nota" in values and "Ada" in values
    assert "Button" not in values
    # The heading is bold.
    heading_cell = next(cell for row in ws.iter_rows() for cell in row if cell.value == "Título")
    assert heading_cell.font.bold is True


def test_csv_export_of_a_single_table_roundtrips_with_quotes_and_commas():
    doc = make_document(
        [
            Block(
                id="",
                type="table",
                rows=[["Name", "Note"], ["Ada", 'Line "one", with comma'], ["Grace", "Plain"]],
                attrs={"header_rows": 1},
            )
        ],
        format_key="csv",
    )
    translated_rows = [
        ["Nombre", "Nota"],
        ["Ada", 'Línea "uno", con coma'],
        ["Grace", "Simple"],
    ]
    outputs = translate(doc, rows_map={0: translated_rows})
    data, ext, media = export_document("csv", doc, outputs, title="Sheet", target_language="es")
    assert ext == "csv" and media.startswith("text/csv")
    parsed = list(csv.reader(io.StringIO(data.decode("utf-8"))))
    assert parsed == translated_rows


def test_csv_export_of_a_mixed_document_keeps_every_block():
    doc, outputs = rich_translated()
    data = export_document("csv", doc, outputs, title="Document", target_language="fr")[0]
    rows = list(csv.reader(io.StringIO(data.decode("utf-8"))))
    flat = [" ".join(row) for row in rows]
    joined = "\n".join(flat)
    for expected in [
        "Título", "Párrafo del cuerpo.", "Paso uno", "Una cita.",
        "Nombre", "Nota", "Línea uno", "print('x')", "[00:00:01.000 --> 00:00:02.500] Hola",
        "button.save", "Guardar", "Leyenda de figura.",
    ]:
        assert expected in joined
    assert all(len(row) <= 3 for row in rows)


# ---------------------------------------------------------------------------
# Subtitle exports
# ---------------------------------------------------------------------------


def test_srt_and_vtt_roundtrip_preserve_cue_timing():
    srt = (
        "1\n00:00:01,000 --> 00:00:03,500\nHello world\n\n"
        "2\n00:00:04,000 --> 00:00:06,250\nSecond cue line one\nline two\n"
    )
    doc = parse_bytes(srt.encode(), "movie.srt")
    outputs = translate(doc, {0: "Hola mundo", 1: "Segunda línea uno\nlínea dos"})

    srt_out = export_document("srt", doc, outputs, target_language="es")[0]
    srt_text = srt_out.decode("utf-8")
    assert srt_text.startswith("1\n00:00:01,000 --> 00:00:03,500\nHola mundo\n\n2\n")
    assert "00:00:04,000 --> 00:00:06,250\nSegunda línea uno\nlínea dos\n" in srt_text
    roundtrip = parse_bytes(srt_out, "translated.srt")
    assert [(b.start, b.end, b.text) for b in roundtrip.blocks] == [
        ("00:00:01.000", "00:00:03.500", "Hola mundo"),
        ("00:00:04.000", "00:00:06.250", "Segunda línea uno\nlínea dos"),
    ]

    doc_vtt = parse_bytes(
        b"WEBVTT\n\n00:00:01.000 --> 00:00:03.000 align:start\nHello\n\n00:04.000 --> 00:06.500\nSecond\n",
        "movie.vtt",
    )
    vtt_outputs = translate(doc_vtt, {0: "Hola", 1: "Segundo"})
    vtt_out = export_document("vtt", doc_vtt, vtt_outputs, target_language="es")[0]
    vtt_text = vtt_out.decode("utf-8")
    assert vtt_text.startswith("WEBVTT\n\n")
    assert "00:00:01.000 --> 00:00:03.000\nHola" in vtt_text
    assert "00:00:04.000 --> 00:00:06.500\nSegundo" in vtt_text
    # Exporter timestamps in the WebVTT file use a dot; the parser keeps cue metadata.
    parsed_vtt = parse_bytes(vtt_out, "translated.vtt")
    assert [(b.start, b.end, b.text) for b in parsed_vtt.blocks] == [
        ("00:00:01.000", "00:00:03.000", "Hola"),
        ("00:00:04.000", "00:00:06.500", "Segundo"),
    ]


def test_subtitle_export_of_a_text_document_converts_every_block_to_a_timed_cue():
    doc, outputs = rich_translated()
    srt_bytes = export_document("srt", doc, outputs, target_language="fr")[0]
    srt_text = srt_bytes.decode("utf-8")
    assert srt_text.startswith("1\n00:00:01,000 --> 00:00:02,500\nHola\n\n2\n")
    cues = parse_bytes(srt_bytes, "converted.srt").blocks
    assert len(cues) == len(doc.blocks)
    texts = [cue.text for cue in cues]
    joined = "\n".join(texts)
    for expected in [
        "Título", "Párrafo del cuerpo.", "Primero", "Paso uno", "Paso dos", "Una cita.",
        "Nombre | Nota", "print('x')", "Hola", "button.save: Guardar", "Leyenda de figura.",
    ]:
        assert expected in joined
    # Cues are strictly ordered and non-overlapping.
    for earlier, later in zip(cues, cues[1:]):
        assert earlier.end <= later.start
    # Original cue timing is preserved first; converted text follows it.
    assert cues[0].text == "Hola"
    assert (cues[0].start, cues[0].end) == ("00:00:01.000", "00:00:02.500")
    vtt_bytes = export_document("vtt", doc, outputs, target_language="fr")[0]
    assert vtt_bytes.decode("utf-8").startswith("WEBVTT\n\n1\n00:00:01.000 --> 00:00:02.500\nHola\n")


# ---------------------------------------------------------------------------
# JSON / localization exports
# ---------------------------------------------------------------------------


def test_json_export_rebuilds_a_localization_tree_and_keeps_non_string_values():
    payload = {
        "title": "Hello",
        "count": 3,
        "enabled": True,
        "items": [{"name": "One"}, {"name": "", "note": "Keep me"}],
        "nested": {"label": "Save"},
    }
    doc = parse_bytes(json.dumps(payload).encode(), "strings.json")
    outputs = initial_output_blocks(doc.blocks)
    mapping = {"title": "Hola", "items[0].name": "Uno", "items[1].note": "Cuídame", "nested.label": "Guardar"}
    for block in outputs:
        if block.status == "pending":
            block.text = mapping[block.key_path]
            block.status = "done"
    data = export_document("json", doc, outputs, title="strings", target_language="es")[0]
    translated = json.loads(data.decode("utf-8"))
    assert translated == {
        "title": "Hola",
        "count": 3,
        "enabled": True,
        "items": [{"name": "Uno"}, {"name": "", "note": "Cuídame"}],
        "nested": {"label": "Guardar"},
    }
    assert "Hola" in data.decode("utf-8")  # UTF-8 output, not \u escapes


def test_yaml_localization_exports_to_json():
    doc = parse_bytes(
        b"title: Hello\nsections:\n  - name: First\n    description: ''\n  - name: Second\n",
        "strings.yaml",
    )
    outputs = translate(doc, {0: "Hola", 1: "Primera", 2: "Segunda"})
    data = export_document("json", doc, outputs, target_language="es")[0]
    assert json.loads(data.decode()) == {
        "title": "Hola",
        "sections": [{"name": "Primera", "description": ""}, {"name": "Segunda"}],
    }


def test_po_document_exports_clean_gettext_json():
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
    mapping = {
        "Save": "Guardar",
        "Open": "Abrir",
        "One file": "Un archivo",
        "%d files": "%d archivos",
        "Fuzzy entry": "Entrada difusa",
    }
    outputs = initial_output_blocks(doc.blocks)
    for index, block in enumerate(outputs):
        if block.status == "pending":
            block.text = mapping[doc.blocks[index].text]
            block.status = "done"
    data = export_document("json", doc, outputs, target_language="es")[0]
    result = json.loads(data.decode())
    assert result["format"] == "gettext"
    assert "Plural-Forms" in result["header"]
    assert [entry["msgid"] for entry in result["entries"]] == ["Save", "Open", "One file", "Fuzzy entry"]
    save, open_entry, plural, fuzzy = result["entries"]
    assert save["msgstr"] == "Guardar"
    assert open_entry["msgctxt"] == "menu" and open_entry["msgstr"] == "Abrir"
    assert plural["msgid_plural"] == "%d files"
    assert plural["msgstr"] == "Un archivo"
    assert plural["msgstr_plural"] == "%d archivos"
    assert "fuzzy" in fuzzy["flags"]
    assert "Old entry" not in data.decode()


def test_generic_json_export_describes_every_block():
    doc, outputs = rich_translated()
    result = json.loads(
        export_document("json", doc, outputs, title="Test Document", target_language="fr")[0].decode()
    )
    assert result["title"] == "Test Document"
    assert result["source_format"] == "md"
    assert result["target_language"] == "fr"
    blocks = result["blocks"]
    assert [block["type"] for block in blocks] == [block.type for block in doc.blocks]
    assert blocks[0] == {"type": "heading", "text": "Título", "level": 1}
    assert blocks[6]["rows"] == [["Nombre", "Nota"], ["Ada", "Línea uno\nLínea dos"]]
    assert blocks[7]["text"] == "print('x')"
    assert blocks[8]["start"] == "00:00:01.000" and blocks[8]["end"] == "00:00:02.500"
    assert blocks[9]["key_path"] == "button.save"
    assert all("status" not in block and "error" not in block for block in blocks)
