"""EPUB exporter: in-place editing when the original source is available."""

from __future__ import annotations

import io
import zipfile

from app.exporters.base import ExportContext, ExporterError, register_exporter
from app.exporters.html_formats import render_html
from app.exporters.html_inplace import export_epub_inplace


def _escape_xml(value: str) -> str:
    return (
        (value or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _fallback_epub(ctx: ExportContext) -> bytes:
    title = _escape_xml(ctx.title or "Translated document")
    language = (ctx.target_language or "en").replace('"', "")
    body = render_html(ctx)
    container = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        "<rootfiles><rootfile full-path=\"OEBPS/content.opf\" "
        'media-type="application/oebps-package+xml"/></rootfiles></container>'
    )
    opf = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="book-id">'
        f'<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:identifier id="book-id">glossaria-export</dc:identifier>'
        f"<dc:title>{title}</dc:title><dc:language>{language}</dc:language></metadata>"
        '<manifest><item id="content" href="content.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/></manifest>'
        '<spine><itemref idref="content"/></spine></package>'
    )
    nav = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
        f"<head><title>{title}</title></head><body>"
        '<nav epub:type="toc" id="toc"><h1>Contents</h1><ol><li><a href="content.xhtml">'
        f"{title}</a></li></ol></nav></body></html>"
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        stored = zipfile.ZipInfo("mimetype")
        stored.compress_type = zipfile.ZIP_STORED
        archive.writestr(stored, "application/epub+zip")
        archive.writestr("META-INF/container.xml", container, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/content.opf", opf, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/content.xhtml", body, compress_type=zipfile.ZIP_DEFLATED)
        archive.writestr("OEBPS/nav.xhtml", nav, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


@register_exporter("epub")
def export_epub(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format == "epub":
        try:
            return export_epub_inplace(ctx)
        except ExporterError:
            pass
    return _fallback_epub(ctx)
