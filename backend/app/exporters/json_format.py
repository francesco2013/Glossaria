"""Structured JSON exporter for localization files and general documents."""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from app.exporters.base import ExportContext, register_exporter
from app.models import OutputBlock
from app.parsers.utils import decode_bytes


def _set_path(tree: Any, path: list[Any], value: str) -> Any:
    if not isinstance(path, list):
        return tree
    if not path:
        return value
    head = path[0]
    rest = path[1:]
    if isinstance(tree, dict):
        key = str(head)
        if key in tree:
            tree[key] = _set_path(tree[key], rest, value)
    elif isinstance(tree, list):
        try:
            index = int(head)
        except (TypeError, ValueError):
            return tree
        if 0 <= index < len(tree):
            tree[index] = _set_path(tree[index], rest, value)
    return tree


def _block_json(block: OutputBlock) -> dict[str, Any] | None:
    if block.type == "table":
        rows = [[str(cell) for cell in row] for row in (block.rows or [])]
        if not rows or not any(cell.strip() for row in rows for cell in row):
            return None
        data: dict[str, Any] = {"type": block.type, "rows": rows}
    else:
        text = block.text or ""
        if not text.strip():
            return None
        data = {"type": block.type, "text": text}
    for field in ("level", "ordered", "start", "end", "key_path"):
        value = getattr(block, field)
        if value is not None:
            data[field] = value
    if block.attrs:
        data["attrs"] = block.attrs
    return data


def _localization_json(ctx: ExportContext) -> Any:
    source_data = ctx.document.source_data or {}
    kind = source_data.get("kind")
    if kind == "json_tree":
        tree = copy.deepcopy(source_data.get("tree"))
        for block in ctx.blocks:
            if block.type != "key_value":
                continue
            path = block.attrs.get("path")
            if isinstance(path, list):
                tree = _set_path(tree, path, block.text or "")
        return tree
    if kind == "po_entries":
        entries = source_data.get("entries") or []
        translations: dict[tuple[int, str], str] = {}
        for block in ctx.blocks:
            if block.type != "key_value":
                continue
            po_index = block.attrs.get("po_index")
            po_field = block.attrs.get("po_field")
            if isinstance(po_index, int) and isinstance(po_field, str):
                translations[(po_index, po_field)] = block.text or ""
        output_entries: list[dict[str, Any]] = []
        for index, entry in enumerate(entries):
            item: dict[str, Any] = {}
            if entry.get("msgctxt"):
                item["msgctxt"] = entry["msgctxt"]
            item["msgid"] = entry.get("msgid", "")
            if entry.get("msgid_plural"):
                item["msgid_plural"] = entry["msgid_plural"]
            item["msgstr"] = translations.get((index, "msgid"), "")
            if entry.get("msgid_plural"):
                item["msgstr_plural"] = translations.get((index, "msgid_plural"), "")
            if entry.get("flags"):
                item["flags"] = list(entry["flags"])
            output_entries.append(item)
        return {
            "format": "gettext",
            "header": source_data.get("header", ""),
            "entries": output_entries,
        }
    blocks = [entry for entry in (_block_json(block) for block in ctx.blocks) if entry is not None]
    return {
        "title": ctx.title,
        "source_format": ctx.document.format,
        "target_language": ctx.target_language or None,
        "blocks": blocks,
    }


@register_exporter("json")
def export_json(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is not None and ctx.document.format == "json":
        try:
            text, encoding = decode_bytes(
                ctx.source_bytes,
                preferred=ctx.document.metadata.encoding,
            )
            done = [
                block
                for block in ctx.blocks
                if block.status == "done" and block.type == "key_value"
            ]
            if not done:
                return ctx.source_bytes
            tree = json.loads(text)
            for block in done:
                path = block.attrs.get("path")
                if isinstance(path, list):
                    tree = _set_path(tree, path, block.text or "")
            indent_match = re.search(r"\n([ \t]+)\"", text)
            indent = len(indent_match.group(1)) if indent_match else None
            ensure_ascii = "\\u" in text
            rendered = json.dumps(tree, ensure_ascii=ensure_ascii, indent=indent)
            if text.endswith("\n"):
                rendered += "\n"
            try:
                return rendered.encode(encoding or "utf-8")
            except Exception:
                return rendered.encode("utf-8")
        except Exception:
            pass
    payload = _localization_json(ctx)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    return text.encode("utf-8")
