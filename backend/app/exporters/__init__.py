"""Exporter registry. Importing this package registers every built-in exporter."""

from app.exporters.base import (  # noqa: F401
    ExporterError,
    ExportContext,
    available_exporters,
    export_document,
    get_exporter,
    register_exporter,
)

# Importing these modules triggers @register_exporter decorators.
from app.exporters import (  # noqa: E402,F401
    docx_format,
    html_formats,
    json_format,
    office_formats,
    subtitles,
    text_formats,
)

__all__ = [
    "ExporterError",
    "ExportContext",
    "available_exporters",
    "export_document",
    "get_exporter",
    "register_exporter",
]
