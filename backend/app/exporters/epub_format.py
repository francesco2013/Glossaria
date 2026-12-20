"""EPUB exporter: in-place editing when the original source is available."""

from __future__ import annotations

import io
import zipfile

from ebooklib.consts import NAMESPACES as EBOOKLIB_NAMESPACES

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
    container_ns = EBOOKLIB_NAMESPACES["CONTAINERNS"]
    opf_ns = EBOOKLIB_NAMESPACES["OPF"]
    dc_ns = EBOOKLIB_NAMESPACES["DC"]
    xhtml_ns = EBOOKLIB_NAMESPACES["XHTML"]
    epub_ns = EBOOKLIB_NAMESPACES["EPUB"]
    container = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<container version="1.0" xmlns="{container_ns}">'
        "<rootfiles><rootfile full-path=\"OEBPS/content.opf\" "
        'media-type="application/oebps-package+xml"/></rootfiles></container>'
    )
    opf = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<package xmlns="{opf_ns}" version="3.0" unique-identifier="book-id">'
        f'<metadata xmlns:dc="{dc_ns}">'
        f'<dc:identifier id="book-id">glossaria-export</dc:identifier>'
        f"<dc:title>{title}</dc:title><dc:language>{language}</dc:language></metadata>"
        '<manifest><item id="content" href="content.xhtml" media-type="application/xhtml+xml"/>'
        '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/></manifest>'
        '<spine><itemref idref="content"/></spine></package>'
    )
    nav = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<html xmlns="{xhtml_ns}" xmlns:epub="{epub_ns}">'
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
