"""Parser registry. Importing this package registers every built-in parser."""

from app.parsers.base import (  # noqa: F401
    ParseCancelledError,
    ParserError,
    RawParse,
    UnsupportedFormatError,
    document_text,
    finalize_document,
    get_parser,
    parse_bytes,
    parse_pasted_text,
    parse_with_format,
    registered_formats,
    register_parser,
    translator_language_label,
)

# Importing the modules below triggers @register_parser decorators.
from app.parsers import ebook, html_docs, images, office, pdf, structured, subtitles, tabular, text  # noqa: E402,F401

__all__ = [
    "ParseCancelledError",
    "ParserError",
    "RawParse",
    "UnsupportedFormatError",
    "document_text",
    "finalize_document",
    "get_parser",
    "parse_bytes",
    "parse_pasted_text",
    "parse_with_format",
    "registered_formats",
    "register_parser",
    "translator_language_label",
]
