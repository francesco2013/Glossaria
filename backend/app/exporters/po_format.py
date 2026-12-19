"""Gettext PO exporter that edits the original catalogue in place."""

from __future__ import annotations

import os
import tempfile

import polib

from app.exporters.base import ExportContext, ExporterError, register_exporter


def _source_entries(po: polib.POFile) -> list[polib.POEntry]:
    return [entry for entry in po if not entry.obsolete and entry.msgid != ""]


def _set_plural(entry: polib.POEntry, index: int, text: str) -> None:
    plural = dict(entry.msgstr_plural or {})
    keys = sorted(int(key) for key in plural.keys()) if plural else []
    target = index if index in keys or not keys else (keys[index] if index < len(keys) else keys[-1])
    plural[target] = text
    entry.msgstr_plural = plural


def _apply_translations(po: polib.POFile, ctx: ExportContext) -> None:
    entries = _source_entries(po)
    for block in ctx.blocks:
        if block.status != "done" or block.type != "key_value":
            continue
        index = block.attrs.get("po_index")
        field = block.attrs.get("po_field")
        if not isinstance(index, int) or not (0 <= index < len(entries)):
            continue
        entry = entries[index]
        if field == "msgid_plural":
            if entry.msgid_plural:
                _set_plural(entry, 1, block.text or "")
        elif entry.msgid_plural:
            _set_plural(entry, 0, block.text or "")
        else:
            entry.msgstr = block.text or ""


def _fallback_po(ctx: ExportContext) -> bytes:
    po = polib.POFile()
    entries = (ctx.document.source_data or {}).get("entries") or []
    translations = {
        (
            block.attrs.get("po_index"),
            block.attrs.get("po_field"),
        ): block.text or ""
        for block in ctx.blocks
        if block.status in ("done", "kept")
    }
    for index, raw in enumerate(entries):
        entry = polib.POEntry(
            msgctxt=raw.get("msgctxt") or None,
            msgid=raw.get("msgid") or "",
            msgid_plural=raw.get("msgid_plural") or None,
            msgstr=translations.get((index, "msgid"), "")
            if not raw.get("msgid_plural")
            else "",
        )
        if raw.get("msgid_plural"):
            entry.msgstr_plural = {
                0: translations.get((index, "msgid"), ""),
                1: translations.get((index, "msgid_plural"), ""),
            }
        if raw.get("flags"):
            entry.flags = list(raw["flags"])
        po.append(entry)
    return str(po).encode("utf-8")


@register_exporter("po")
def export_po(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is None or ctx.document.format != "po":
        return _fallback_po(ctx)
    if not any(block.status == "done" for block in ctx.blocks):
        return ctx.source_bytes
    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".po", delete=False) as handle:
            handle.write(ctx.source_bytes)
            temp_path = handle.name
        po = polib.pofile(temp_path)
        _apply_translations(po, ctx)
        return str(po).encode("utf-8")
    except ExporterError:
        raise
    except Exception as exc:
        raise ExporterError(f"Could not rebuild the original PO file: {exc}") from exc
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass
