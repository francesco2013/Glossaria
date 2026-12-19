"""Small shared helpers for text decoding and block creation."""

from __future__ import annotations

import re
from typing import Any

from app.models import Block

try:  # optional charset detection gives better results for legacy encodings
    from charset_normalizer import from_bytes as _charset_from_bytes
except Exception:  # pragma: no cover
    _charset_from_bytes = None  # type: ignore[assignment]

# These single-byte encodings often win charset-normalizer's internal scoring on
# Western European text even though CP1252 is almost always the right answer.
_EXOTIC_SINGLE_BYTE_ENCODINGS = {
    "hp_roman8",
    "roman8",
    "mac_roman",
    "macroman",
    "cp437",
    "cp850",
    "cp852",
    "cp858",
    "iso8859_10",
    "iso8859_11",
    "cp1006",
    "cp1125",
}


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u00a0", " ").replace("\u2028", "\n").replace("\u2029", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return text.strip("\n")


def clean_inline(value: Any) -> str:
    return re.sub(r"[ \t]+", " ", clean_text(value)).strip()


def decode_bytes(data: bytes, preferred: str | None = None) -> tuple[str, str]:
    """Decode bytes using BOMs, a preferred encoding, UTF-8, then detection."""
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace"), "utf-8-sig"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace"), "utf-16"
    encodings: list[str] = []
    if preferred:
        encodings.append(preferred)
    encodings += ["utf-8", "utf-8-sig"]
    for encoding in encodings:
        try:
            return data.decode(encoding), encoding
        except (UnicodeDecodeError, LookupError):
            continue
    if _charset_from_bytes is not None:
        try:
            matches = list(_charset_from_bytes(data))
            if matches:
                encoding = matches[0].encoding
                normalized = str(encoding).lower().replace("-", "_")
                if normalized in _EXOTIC_SINGLE_BYTE_ENCODINGS:
                    try:
                        return data.decode("cp1252"), "cp1252"
                    except UnicodeDecodeError:
                        pass
                try:
                    return data.decode(encoding, errors="replace"), encoding
                except LookupError:
                    pass
        except Exception:
            pass
    for encoding in ("cp1252", "latin-1"):
        try:
            return data.decode(encoding, errors="replace"), encoding
        except LookupError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8"


def make_block(
    block_type: str,
    text: str = "",
    *,
    translate: bool = True,
    rows: list[list[str]] | None = None,
    **kwargs: Any,
) -> Block:
    """Create a block, setting sensible translatability defaults."""
    if block_type == "code":
        translate = False
    return Block(
        id="",
        type=block_type,  # type: ignore[arg-type]
        text=text,
        rows=rows,
        translatable=translate,
        **kwargs,
    )


BULLET_RE = re.compile(r"^(\s*)(?:[-*•–—·▪●◦])\s+(.+)$")
ORDERED_RE = re.compile(r"^(\s*)(\d{1,9})[.)、]\s+(.+)$")
_META_CHARSET_RE = re.compile(
    rb"<meta[^>]+charset\s*=\s*[\"']?\s*([A-Za-z0-9._:-]+)", re.IGNORECASE
)
_XML_ENCODING_RE = re.compile(
    rb"<\?xml[^>]+encoding\s*=\s*[\"']([A-Za-z0-9._:-]+)", re.IGNORECASE
)


def detect_markup_charset(data: bytes) -> str | None:
    """Read a declared charset from an HTML <meta> tag or an XML declaration."""
    head = data[:8192]
    for pattern in (_META_CHARSET_RE, _XML_ENCODING_RE):
        match = pattern.search(head)
        if match:
            try:
                return match.group(1).decode("ascii")
            except UnicodeDecodeError:
                continue
    return None


def marker_from_line(line: str) -> tuple[str, str, str, int] | None:
    """Return (kind, ordered, text, level) if a text line begins a bullet/numbered item."""
    match = BULLET_RE.match(line)
    if match:
        level = max(1, len(match.group(1).expandtabs(4)) // 2 + 1)
        return "list_item", "false", match.group(2).strip(), level
    match = ORDERED_RE.match(line)
    if match:
        level = max(1, len(match.group(1).expandtabs(4)) // 2 + 1)
        return "list_item", "true", match.group(3).strip(), level
    return None
