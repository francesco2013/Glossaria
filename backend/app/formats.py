"""Input/output format catalog shared by the parser and exporter registries."""

from __future__ import annotations

FORMAT_LABELS: dict[str, str] = {
    "txt": "Plain text",
    "md": "Markdown",
    "pdf": "PDF document",
    "docx": "Word document",
    "odt": "OpenDocument text",
    "pptx": "PowerPoint presentation",
    "xlsx": "Excel workbook",
    "csv": "CSV spreadsheet",
    "html": "HTML document",
    "epub": "EPUB ebook",
    "rtf": "Rich Text Format",
    "srt": "SubRip subtitles",
    "vtt": "WebVTT subtitles",
    "json": "JSON localization",
    "yaml": "YAML localization",
    "po": "Gettext PO localization",
    "image": "Image (OCR)",
    "paste": "Pasted content",
}

# Canonical parser key -> file extensions handled by it.
PARSER_EXTENSIONS: dict[str, list[str]] = {
    "txt": [".txt", ".text", ".log"],
    "md": [".md", ".markdown", ".mdown"],
    "pdf": [".pdf"],
    "docx": [".docx"],
    "odt": [".odt"],
    "pptx": [".pptx"],
    "xlsx": [".xlsx", ".xlsm"],
    "csv": [".csv", ".tsv"],
    "html": [".html", ".htm", ".xhtml"],
    "epub": [".epub"],
    "rtf": [".rtf"],
    "srt": [".srt"],
    "vtt": [".vtt"],
    "json": [".json"],
    "yaml": [".yaml", ".yml"],
    "po": [".po", ".pot"],
    "image": [".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".gif"],
}

EXTENSION_TO_PARSER: dict[str, str] = {
    ext: parser for parser, exts in PARSER_EXTENSIONS.items() for ext in exts
}

# Input format -> a sensible matching/default export format.
# Formats without a one-to-one exporter map to the closest clean intermediate.
DEFAULT_EXPORT: dict[str, str] = {
    "txt": "txt",
    "md": "md",
    "pdf": "pdf",
    "docx": "docx",
    "odt": "docx",
    "pptx": "docx",
    "xlsx": "xlsx",
    "csv": "csv",
    "html": "html",
    "epub": "html",
    "rtf": "docx",
    "srt": "srt",
    "vtt": "vtt",
    "json": "json",
    "yaml": "json",
    "po": "json",
    "image": "txt",
    "paste": "md",
    "markdown": "md",
}

EXPORT_FORMATS: list[dict[str, str]] = [
    {"id": "docx", "label": "Word (.docx)", "extension": "docx", "mime": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
    {"id": "pdf", "label": "PDF (.pdf)", "extension": "pdf", "mime": "application/pdf"},
    {"id": "md", "label": "Markdown (.md)", "extension": "md", "mime": "text/markdown; charset=utf-8"},
    {"id": "txt", "label": "Plain text (.txt)", "extension": "txt", "mime": "text/plain; charset=utf-8"},
    {"id": "html", "label": "HTML (.html)", "extension": "html", "mime": "text/html; charset=utf-8"},
    {"id": "json", "label": "Structured JSON (.json)", "extension": "json", "mime": "application/json; charset=utf-8"},
    {"id": "srt", "label": "SubRip subtitles (.srt)", "extension": "srt", "mime": "application/x-subrip; charset=utf-8"},
    {"id": "vtt", "label": "WebVTT subtitles (.vtt)", "extension": "vtt", "mime": "text/vtt; charset=utf-8"},
    {"id": "xlsx", "label": "Excel workbook (.xlsx)", "extension": "xlsx", "mime": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"},
    {"id": "csv", "label": "CSV (.csv)", "extension": "csv", "mime": "text/csv; charset=utf-8"},
]

INPUT_FORMATS: list[dict[str, str]] = [
    {"id": key, "label": FORMAT_LABELS[key], "extensions": PARSER_EXTENSIONS.get(key, [])}
    for key in FORMAT_LABELS
    if key in PARSER_EXTENSIONS
]
