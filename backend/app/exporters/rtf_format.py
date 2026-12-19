"""RTF exporter with best-effort in-place replacement and a generated fallback."""

from __future__ import annotations

from app.exporters.base import ExportContext, register_exporter
from app.parsers.utils import decode_bytes


def _rtf_escape(text: str) -> str:
    output: list[str] = []
    for char in text:
        code = ord(char)
        if char in "\\{}":
            output.append("\\" + char)
        elif char == "\n":
            output.append("\\par ")
        elif char == "\t":
            output.append("\\tab ")
        elif char == "\r":
            continue
        elif code < 128:
            output.append(char)
        elif code <= 0xFFFF:
            output.append(f"\\u{code if code < 32768 else code - 65536}?")
        else:
            output.append("?")
    return "".join(output)


def _fallback_rtf(ctx: ExportContext) -> bytes:
    parts = [
        "{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Times New Roman;}}\\f0\\fs24 "
    ]
    for block in ctx.blocks:
        if block.status not in ("done", "kept"):
            continue
        if block.type == "table":
            text = "\\tab ".join(
                " | ".join(str(cell) for cell in row) for row in (block.rows or [])
            )
        else:
            text = block.text or ""
        if text.strip():
            parts.append(_rtf_escape(text) + "\\par ")
    parts.append("}")
    return "".join(parts).encode("latin-1", errors="replace")


@register_exporter("rtf")
def export_rtf(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is None or ctx.document.format != "rtf":
        return _fallback_rtf(ctx)
    if not any(block.status == "done" for block in ctx.blocks):
        return ctx.source_bytes
    try:
        text, encoding = decode_bytes(ctx.source_bytes, preferred="latin-1")
        cursor = 0
        # Map translated blocks back to source blocks by index.
        replacements: list[tuple[int, int, str]] = []
        for source, output in zip(ctx.document.blocks, ctx.blocks):
            if output.status != "done" or not output.translatable or output.type == "code":
                continue
            original = source.text or ""
            if not original:
                continue
            found = text.find(original, cursor)
            if found < 0:
                return _fallback_rtf(ctx)
            replacements.append((found, found + len(original), _rtf_escape(output.text or "")))
            cursor = found + len(original)
        for start, end, replacement in sorted(replacements, key=lambda item: item[0], reverse=True):
            text = text[:start] + replacement + text[end:]
        try:
            return text.encode(encoding or "latin-1")
        except Exception:
            return text.encode("latin-1", errors="replace")
    except Exception:
        return _fallback_rtf(ctx)
