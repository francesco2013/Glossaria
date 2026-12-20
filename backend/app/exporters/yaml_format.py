"""YAML exporter that rewrites only translated scalar values in place."""

from __future__ import annotations

import json

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode
from yaml.resolver import BaseResolver

from app.exporters.base import ExportContext, ExporterError, register_exporter
from app.parsers.utils import decode_bytes

_STRING_TAG = BaseResolver.DEFAULT_SCALAR_TAG


def _string_nodes(node: object, path: list[object], found: dict[tuple[object, ...], ScalarNode]) -> None:
    if isinstance(node, MappingNode):
        for key_node, value_node in node.value:
            key = str(getattr(key_node, "value", ""))
            child_path = [*path, key]
            if isinstance(value_node, ScalarNode):
                if getattr(value_node, "tag", "") == _STRING_TAG:
                    found[tuple(child_path)] = value_node
            elif isinstance(value_node, (MappingNode, SequenceNode)):
                _string_nodes(value_node, child_path, found)
        return
    if isinstance(node, SequenceNode):
        for index, value_node in enumerate(node.value):
            child_path = [*path, index]
            if isinstance(value_node, ScalarNode):
                if getattr(value_node, "tag", "") == _STRING_TAG:
                    found[tuple(child_path)] = value_node
            elif isinstance(value_node, (MappingNode, SequenceNode)):
                _string_nodes(value_node, child_path, found)


def _fallback_yaml(ctx: ExportContext) -> bytes:
    source_data = ctx.document.source_data or {}
    tree = source_data.get("tree")
    return yaml.safe_dump(tree, allow_unicode=True, sort_keys=False).encode("utf-8")


@register_exporter("yaml")
def export_yaml(ctx: ExportContext) -> bytes:
    if ctx.source_bytes is None or ctx.document.format != "yaml":
        return _fallback_yaml(ctx)
    try:
        text, encoding = decode_bytes(
            ctx.source_bytes,
            preferred=ctx.document.metadata.encoding,
        )
        done = [block for block in ctx.blocks if block.status == "done" and block.translatable]
        if not done:
            return ctx.source_bytes
        documents = list(yaml.compose_all(text))
        if len(documents) != 1:
            return _fallback_yaml(ctx)
        found: dict[tuple[object, ...], ScalarNode] = {}
        _string_nodes(documents[0], [], found)
        replacements: list[tuple[int, int, str]] = []
        for block in done:
            path = block.attrs.get("path")
            if not isinstance(path, list):
                raise ExporterError("The YAML source path is missing for a translated value.")
            node = found.get(tuple(path))
            if node is None:
                raise ExporterError("The YAML source path no longer matches the original file.")
            replacements.append(
                (
                    int(node.start_mark.index),
                    int(node.end_mark.index),
                    json.dumps(block.text or "", ensure_ascii=False),
                )
            )
        for start, end, replacement in sorted(replacements, key=lambda item: item[0], reverse=True):
            text = text[:start] + replacement + text[end:]
        try:
            return text.encode(encoding or "utf-8")
        except Exception:
            return text.encode("utf-8")
    except ExporterError:
        raise
    except Exception as exc:
        raise ExporterError(f"Could not rebuild the original YAML file: {exc}") from exc
