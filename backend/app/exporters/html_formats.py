"""HTML and PDF exporters with a shared editorial stylesheet."""

from __future__ import annotations

import html
import re

from app.exporters.base import ExportContext, ExporterError, register_exporter
from app.exporters.html_inplace import export_html_inplace
from app.exporters.helpers import (
    ListCounter,
    is_rtl_language,
    safe_language,
    subtitle_time_range,
    table_rows,
)
from app.exporters.pdf_inplace import export_pdf_inplace

_CSS = """
:root { color-scheme: light; }
@page {
  size: A4;
  margin: 22mm 20mm 24mm 20mm;
  @bottom-center {
    content: counter(page);
    font-family: "Inter", "Segoe UI", Arial, "DejaVu Sans", sans-serif;
    font-size: 8.5pt;
    color: #8a8175;
  }
}
* { box-sizing: border-box; }
html { font-size: 11pt; -webkit-text-size-adjust: 100%; }
body {
  margin: 0 auto;
  max-width: 800px;
  padding: 56px 44px 72px;
  background: #fffdf9;
  color: #211e1a;
  font-family: "Iowan Old Style", "Palatino Linotype", "Book Antiqua", "Noto Serif", Georgia, "DejaVu Serif", serif;
  line-height: 1.62;
  overflow-wrap: break-word;
}
h1, h2, h3, h4, h5, h6 {
  font-family: "Inter", "Avenir Next", "Segoe UI", "Noto Sans", Arial, "DejaVu Sans", sans-serif;
  color: #171512;
  line-height: 1.22;
  letter-spacing: -0.012em;
  margin: 1.7em 0 0.55em;
  break-after: avoid;
  page-break-after: avoid;
}
h1 { font-size: 2.05em; margin-top: 0.2em; padding-bottom: 0.32em; border-bottom: 1px solid #ddd4c5; font-weight: 650; }
h2 { font-size: 1.55em; font-weight: 640; }
h3 { font-size: 1.27em; font-weight: 620; }
h4 { font-size: 1.1em; font-weight: 620; }
h5 { font-size: 1em; font-weight: 620; text-transform: uppercase; letter-spacing: 0.06em; color: #5d5549; }
h6 { font-size: 0.92em; font-weight: 620; text-transform: uppercase; letter-spacing: 0.08em; color: #6d6458; }
p { margin: 0 0 1em; text-align: justify; hyphens: auto; }
blockquote {
  margin: 1.25em 0;
  padding: 0.15em 0 0.15em 1.15em;
  border-left: 3px solid #a98a4f;
  color: #4e473d;
  font-style: italic;
  break-inside: avoid;
}
blockquote p { margin: 0; text-align: left; }
pre {
  margin: 1.15em 0;
  padding: 14px 16px;
  background: #f5f1e9;
  border: 1px solid #e6dfd2;
  border-radius: 7px;
  font-family: "JetBrains Mono", "SFMono-Regular", Consolas, "Liberation Mono", "DejaVu Sans Mono", monospace;
  font-size: 0.82em;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  break-inside: avoid;
}
pre code { font-family: inherit; background: none; padding: 0; border: 0; }
:not(pre) > code {
  font-family: "JetBrains Mono", "SFMono-Regular", Consolas, "Liberation Mono", "DejaVu Sans Mono", monospace;
  font-size: 0.86em;
  background: #f3eee5;
  padding: 1px 4px;
  border-radius: 4px;
}
table {
  width: 100%;
  margin: 1.2em 0;
  border-collapse: collapse;
  font-family: "Inter", "Segoe UI", "Noto Sans", Arial, "DejaVu Sans", sans-serif;
  font-size: 0.88em;
  line-height: 1.45;
}
thead { display: table-header-group; }
tr { break-inside: avoid; page-break-inside: avoid; }
th, td { border: 1px solid #ddd5c8; padding: 8px 10px; vertical-align: top; text-align: left; }
th { background: #f4eee3; color: #2b251e; font-weight: 640; }
td { background: #fffdf9; }
.list-block { margin: 0 0 1em; }
.list-row { margin: 0.24em 0; padding-left: 1.75em; text-indent: -1.75em; }
.list-marker {
  display: inline-block;
  width: 1.6em;
  margin-right: 0.15em;
  color: #9a7b3f;
  font-family: "Inter", "Segoe UI", "Noto Sans", Arial, "DejaVu Sans", sans-serif;
  font-weight: 650;
  font-size: 0.94em;
  text-indent: 0;
  text-align: right;
  vertical-align: top;
}
.list-text { white-space: pre-wrap; }
.cue {
  margin: 0 0 1em;
  padding: 0.6em 0.85em;
  border-left: 2px solid #d8cdbb;
  background: #fbf8f1;
  break-inside: avoid;
}
.cue-time {
  display: block;
  margin-bottom: 0.22em;
  font-family: "JetBrains Mono", "SFMono-Regular", Consolas, "Liberation Mono", "DejaVu Sans Mono", monospace;
  font-size: 0.72em;
  color: #8a7c67;
}
.cue p { margin: 0; text-align: left; white-space: pre-wrap; }
.kv { margin: 0 0 0.72em; }
.kv-key {
  display: inline-block;
  margin-right: 0.5em;
  padding: 1px 6px;
  border-radius: 4px;
  background: #f3eee5;
  color: #8a6727;
  font-family: "JetBrains Mono", "SFMono-Regular", Consolas, "Liberation Mono", "DejaVu Sans Mono", monospace;
  font-size: 0.77em;
  overflow-wrap: anywhere;
  vertical-align: 0.08em;
}
.kv-value { white-space: pre-wrap; }
.caption { color: #6d6458; font-size: 0.9em; font-style: italic; margin-top: -0.35em; text-align: left; }
hr { border: 0; border-top: 1px solid #ddd4c5; margin: 2em 0; }
[dir="rtl"] body { text-align: right; }
[dir="rtl"] p { text-align: justify; }
[dir="rtl"] th, [dir="rtl"] td { text-align: right; }
[dir="rtl"] .list-row { padding-left: 0; padding-right: 1.75em; text-indent: 1.75em; }
[dir="rtl"] .list-marker { text-indent: 0; text-align: left; }
[dir="rtl"] .kv-key { margin-right: 0; margin-left: 0.5em; }
[dir="rtl"] .cue { border-left: 0; border-right: 2px solid #d8cdbb; }
@media screen {
  body { box-shadow: 0 1px 0 rgba(0, 0, 0, 0.02); }
}
@media print {
  html, body { background: #ffffff; }
  body { max-width: none; padding: 0; }
}
"""


def _esc(value: str) -> str:
    return html.escape(value or "", quote=False)


def _br(value: str) -> str:
    return _esc(value).replace("\n", "<br>")


def _heading_html(level: int | None) -> tuple[str, str]:
    value = max(1, min(6, int(level or 1)))
    return f"h{value}", f"h{value}"


def render_body_html(ctx: ExportContext) -> str:
    parts: list[str] = []
    counter = ListCounter()
    list_rows: list[str] = []

    def flush_list() -> None:
        nonlocal list_rows
        if list_rows:
            parts.append('<div class="list-block" role="list">\n' + "\n".join(list_rows) + "\n</div>")
            list_rows = []

    for block in ctx.blocks:
        kind = block.type
        if kind != "list_item":
            flush_list()
            counter.reset()
        if kind == "heading":
            text = re.sub(r"\s+", " ", (block.text or "").strip())
            if not text:
                continue
            tag, _ = _heading_html(block.level)
            parts.append(f"<{tag}>{_esc(text)}</{tag}>")
        elif kind == "paragraph":
            text = (block.text or "").strip("\n")
            if text.strip():
                parts.append(f"<p>{_br(text)}</p>")
        elif kind == "quote":
            text = (block.text or "").strip("\n")
            if text.strip():
                parts.append(f"<blockquote><p>{_br(text)}</p></blockquote>")
        elif kind == "caption":
            text = (block.text or "").strip("\n")
            if text.strip():
                parts.append(f'<p class="caption">{_br(text)}</p>')
        elif kind == "list_item":
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            marker = counter.marker(block)
            level = max(1, min(9, int(block.level or 1)))
            indent = f"margin-left: {(level - 1) * 1.25:.2f}em;" if level > 1 else ""
            list_rows.append(
                f'<div class="list-row" role="listitem" style="{indent}">'
                f'<span class="list-marker">{_esc(marker)}</span>'
                f'<span class="list-text">{_br(text)}</span></div>'
            )
        elif kind == "table":
            rows = table_rows(block)
            if not rows:
                continue
            header_rows = 0
            try:
                header_rows = max(0, min(len(rows), int(block.attrs.get("header_rows") or 0)))
            except (TypeError, ValueError):
                header_rows = 0
            html_rows: list[str] = []
            if header_rows > 0:
                html_rows.append("<thead>")
                for row in rows[:header_rows]:
                    cells = "".join(f'<th scope="col">{_br(cell)}</th>' for cell in row)
                    html_rows.append(f"<tr>{cells}</tr>")
                html_rows.append("</thead>")
            if header_rows < len(rows):
                html_rows.append("<tbody>")
                for row in rows[header_rows:]:
                    cells = "".join(f"<td>{_br(cell)}</td>" for cell in row)
                    html_rows.append(f"<tr>{cells}</tr>")
                html_rows.append("</tbody>")
            parts.append('<div class="table-wrap"><table>\n' + "\n".join(html_rows) + "\n</table></div>")
        elif kind == "code":
            content = (block.text or "").strip("\n")
            if not content.strip():
                continue
            language = re.sub(r"[^A-Za-z0-9_+#.-]", "", str(block.attrs.get("language") or ""))[:30]
            class_attr = f' class="language-{language}"' if language else ""
            parts.append(f"<pre><code{class_attr}>{_esc(content)}</code></pre>")
        elif kind == "subtitle":
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            time_range = subtitle_time_range(block, sep=".")
            time_html = f'<span class="cue-time">{_esc(time_range)}</span>' if time_range else ""
            parts.append(f'<div class="cue">{time_html}<p>{_br(text)}</p></div>')
        elif kind == "key_value":
            text = (block.text or "").strip("\n")
            if not text.strip():
                continue
            if block.key_path and not block.attrs.get("definition_term"):
                parts.append(
                    f'<div class="kv"><span class="kv-key">{_esc(str(block.key_path))}</span>'
                    f'<span class="kv-value">{_br(text)}</span></div>'
                )
            else:
                parts.append(f"<p>{_br(text)}</p>")
        else:
            text = (block.text or "").strip("\n")
            if text.strip():
                parts.append(f"<p>{_br(text)}</p>")
    flush_list()
    return "\n".join(parts)


def render_html(ctx: ExportContext) -> str:
    lang = safe_language(ctx.target_language)
    rtl = is_rtl_language(ctx.target_language)
    direction = ' dir="rtl"' if rtl else ""
    title = _esc(ctx.title)
    body = render_body_html(ctx)
    if not body.strip():
        body = '<p class="caption">This document contains no translated text.</p>'
    return (
        "<!DOCTYPE html>\n"
        f'<html lang="{lang}"{direction}>\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="generator" content="Glossaria">\n'
        f"<title>{title}</title>\n<style>{_CSS}</style>\n</head>\n"
        f"<body>\n{body}\n</body>\n</html>\n"
    )


@register_exporter("html")
def export_html(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format == "html":
        try:
            return export_html_inplace(ctx)
        except ExporterError:
            pass
    return render_html(ctx).encode("utf-8")


@register_exporter("pdf")
def export_pdf(ctx: ExportContext) -> bytes:
    if ctx.document.format == "pdf" and any(
        marker in warning.lower()
        for warning in ctx.document.warnings
        for marker in ("ocr is unavailable", "ocr could not be completed", "no text could be recognized", "could not be read", "could not be fully parsed")
    ):
        ctx.notices.append("Some PDF pages could not be fully read. Review the document's parsing notes.")
    if ctx.source_bytes is not None and ctx.document.format == "pdf":
        try:
            return export_pdf_inplace(ctx)
        except ExporterError:
            ctx.notices.append("This PDF was rebuilt with a readable layout to include all translated text. The original page layout and graphics may differ.")
    try:
        from weasyprint import HTML
    except Exception as exc:  # pragma: no cover - optional system dependency
        raise ExporterError(
            "PDF export needs WeasyPrint and its system libraries (Pango). Install the backend "
            "requirements, or export to DOCX/HTML instead."
        ) from exc
    document = render_html(ctx)
    try:
        pdf = HTML(string=document).write_pdf()
    except Exception as exc:
        raise ExporterError(f"PDF export failed: {exc}") from exc
    if not pdf:
        raise ExporterError("PDF export produced an empty file.")
    return bytes(pdf)
