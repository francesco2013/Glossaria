"""Structured localization parsers: JSON, YAML, and gettext PO."""

from __future__ import annotations

import datetime as _dt
import json
import os
import tempfile
from typing import Any

import polib
import yaml

from app.models import Block
from app.parsers.base import ParserError, RawParse, register_parser
from app.parsers.utils import decode_bytes


def _json_safe(value: Any) -> Any:
    """Copy a parsed tree into JSON-serializable data without changing strings."""
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, (_dt.datetime, _dt.date, _dt.time)):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (set, frozenset)):
        return [_json_safe(item) for item in value]
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _display_path(parts: list[Any]) -> str:
    display = ""
    for part in parts:
        if isinstance(part, int):
            display += f"[{part}]"
        elif not display:
            display = str(part)
        else:
            display += f".{part}"
    return display or "$"


def _collect_strings(
    value: Any, path: list[Any], out: list[Block], field_counts: dict[str, int]) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            child_path = path + [str(key)]
            if isinstance(child, str):
                _add_leaf(child, child_path, out, field_counts)
            elif isinstance(child, (dict, list)):
                _collect_strings(child, child_path, out, field_counts)
        return
    if isinstance(value, list):
        for index, child in enumerate(value):
            child_path = path + [index]
            if isinstance(child, str):
                _add_leaf(child, child_path, out, field_counts)
            elif isinstance(child, (dict, list)):
                _collect_strings(child, child_path, out, field_counts)
        return
    if isinstance(value, str):
        _add_leaf(value, path, out, field_counts)


def _add_leaf(text: str, path: list[Any], out: list[Block], field_counts: dict[str, int]) -> None:
    if not text.strip():
        # Empty strings carry no translatable content; the exporter keeps them in the tree.
        return
    out.append(
        Block(
            id="",
            type="key_value",
            text=text,
            key_path=_display_path(path),
            translatable=True,
            attrs={"path": list(path)},
        )
    )
    display = _display_path(path)
    field_counts[display] = field_counts.get(display, 0) + 1


def _tree_result(root: Any, kind: str, encoding: str) -> RawParse:
    blocks: list[Block] = []
    counts: dict[str, int] = {}
    _collect_strings(root, [], blocks, counts)
    warnings: list[str] = []
    if not blocks:
        warnings.append("No translatable string values were found in this file.")
    return RawParse(
        blocks=blocks,
        warnings=warnings,
        encoding=encoding,
        source_data={"kind": kind, "tree": root, "original_format": kind},
    )


@register_parser("json")
def parse_json(data: bytes, filename: str | None) -> RawParse:
    text, encoding = decode_bytes(data)
    try:
        root = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ParserError(
            f"Could not parse JSON at line {exc.lineno}, column {exc.colno}: {exc.msg}."
        ) from exc
    return _tree_result(_json_safe(root), "json_tree", encoding)


@register_parser("yaml")
def parse_yaml(data: bytes, filename: str | None) -> RawParse:
    text, encoding = decode_bytes(data)
    try:
        documents = list(yaml.safe_load_all(text))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        location = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        problem = getattr(exc, "problem", None) or str(exc)
        raise ParserError(f"Could not parse YAML{location}: {problem}.") from exc
    non_empty = [doc for doc in documents if doc is not None]
    if not non_empty:
        return RawParse(
            blocks=[],
            warnings=["The YAML file contains no data."],
            encoding=encoding,
            source_data={"kind": "json_tree", "tree": None, "original_format": "yaml"},
        )
    root = _json_safe(non_empty[0] if len(non_empty) == 1 else non_empty)
    raw = _tree_result(root, "json_tree", encoding)
    if len(non_empty) > 1:
        raw.source_data["original_format"] = "yaml"
    return raw


@register_parser("po")
def parse_po(data: bytes, filename: str | None) -> RawParse:
    # polib reads from a path and detects the charset declared in the header.
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".po", delete=False) as handle:
            handle.write(data)
            tmp_path = handle.name
        try:
            po = polib.pofile(tmp_path)
        except Exception as exc:
            raise ParserError(f"Could not parse the PO file: {exc}") from exc
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    blocks: list[Block] = []
    entries: list[dict[str, Any]] = []
    header = ""
    try:
        header_entry = po.metadata_as_entry()
        header = header_entry.msgstr if header_entry is not None else ""
    except Exception:
        header = "\n".join(f"{key}: {value}" for key, value in (po.metadata or {}).items())
    skipped_obsolete = 0
    for entry in po:
        if entry.obsolete:
            skipped_obsolete += 1
            continue
        if entry.msgid == "":
            # The header entry holds metadata (plural forms, charset, etc.).
            if not header:
                header = entry.msgstr or ""
            continue
        index = len(entries)
        entries.append(
            {
                "msgctxt": entry.msgctxt or "",
                "msgid": entry.msgid,
                "msgid_plural": entry.msgid_plural or "",
                "flags": list(entry.flags),
            }
        )
        label = entry.msgctxt or f"message[{index}]"
        blocks.append(
            Block(
                id="",
                type="key_value",
                text=entry.msgid,
                key_path=f"{label} :: msgid",
                translatable=True,
                attrs={"po_index": index, "po_field": "msgid"},
            )
        )
        if entry.msgid_plural:
            blocks.append(
                Block(
                    id="",
                    type="key_value",
                    text=entry.msgid_plural,
                    key_path=f"{label} :: msgid_plural",
                    translatable=True,
                    attrs={"po_index": index, "po_field": "msgid_plural"},
                )
            )
    warnings: list[str] = []
    if skipped_obsolete:
        warnings.append(f"{skipped_obsolete} obsolete PO entr{'y was' if skipped_obsolete == 1 else 'ies were'} skipped.")
    if not entries:
        warnings.append("No translatable messages were found in the PO file.")
    return RawParse(
        blocks=blocks,
        warnings=warnings,
        encoding="utf-8",
        source_data={
            "kind": "po_entries",
            "entries": entries,
            "header": header,
            "original_format": "po",
        },
    )
