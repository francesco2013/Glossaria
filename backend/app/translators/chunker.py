"""Context-aware, structure-preserving chunking for translation.

Documents are split on structural block boundaries. Tables are never split
across chunks unless a single table is larger than the character budget; in
that case row groups become units and are re-assembled afterwards. Code blocks
are kept intact and never sent for translation. Subtitle timestamps live in
block metadata, outside the translatable text, so chunking cannot alter them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.models import Block, TranslationSettings


@dataclass
class Unit:
    unit_id: str
    block_index: int
    kind: str
    text: str | None = None
    rows: list[list[str]] | None = None
    part_index: int = 0
    part_count: int = 1
    key_hint: str | None = None
    row_start: int = 0
    row_end: int = 0
    separator: str = ""

    @property
    def is_table(self) -> bool:
        return self.kind == "table"

    def size(self) -> int:
        if self.rows is not None:
            return sum(len(cell) for row in self.rows for cell in row) + 2 * sum(
                len(row) for row in self.rows
            )
        return len(self.text or "")

    def context_text(self) -> str:
        if self.rows is not None:
            return "\n".join(" | ".join(row) for row in self.rows)
        return self.text or ""

    def payload(self) -> dict[str, Any]:
        data: dict[str, Any] = {"id": self.unit_id, "type": self.kind}
        if self.kind == "table":
            data["rows"] = self.rows or []
        else:
            data["text"] = self.text or ""
        if self.kind == "key_value" and self.key_hint:
            data["key"] = self.key_hint
        return data


@dataclass
class Chunk:
    index: int
    units: list[Unit]
    context_before: str = ""
    context_after: str = ""
    block_indices: list[int] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.block_indices:
            self.block_indices = list(dict.fromkeys(unit.block_index for unit in self.units))

    def char_count(self) -> int:
        return sum(unit.size() for unit in self.units)

    def payload(self) -> list[dict[str, Any]]:
        return [unit.payload() for unit in self.units]


def _table_size(row: list[str]) -> int:
    return sum(len(cell) for cell in row) + 2 * len(row)


def _split_table_block(block: Block, max_chars: int) -> list[Unit]:
    rows = [list(row) for row in (block.rows or []) if row is not None]
    if not rows:
        return []
    total = sum(_table_size(row) for row in rows)
    if total <= max_chars or len(rows) == 1:
        return [
            Unit(
                unit_id=block.id,
                block_index=-1,
                kind="table",
                rows=rows,
                part_index=0,
                part_count=1,
                row_start=0,
                row_end=len(rows),
            )
        ]
    groups: list[list[list[str]]] = []
    current: list[list[str]] = []
    current_size = 0
    for row in rows:
        size = _table_size(row)
        if current and current_size + size > max_chars:
            groups.append(current)
            current = []
            current_size = 0
        current.append(row)
        current_size += size
    if current:
        groups.append(current)
    units: list[Unit] = []
    total_rows = len(rows)
    row_cursor = 0
    for part_index, group in enumerate(groups):
        row_count = len(group)
        units.append(
            Unit(
                unit_id=f"{block.id}#p{part_index}",
                block_index=-1,
                kind="table",
                rows=group,
                part_index=part_index,
                part_count=len(groups),
                row_start=row_cursor,
                row_end=row_cursor + row_count,
            )
        )
        row_cursor += row_count
    return units


def build_all_units(blocks: list[Block], max_chars: int) -> list[Unit]:
    """Create ordered translation units; indices refer to positions in ``blocks``."""
    units: list[Unit] = []
    for block_index, block in enumerate(blocks):
        if not needs_translation(block):
            continue
        if block.type == "table":
            table_units = _split_table_block(block, max_chars)
            for unit in table_units:
                unit.block_index = block_index
            units.extend(table_units)
            continue
        text = block.text or ""
        if not text.strip():
            continue
        # PDF extraction sometimes produces page-sized paragraphs. Split at
        # whitespace when possible and retain the separator for reassembly.
        parts: list[tuple[str, str]] = []
        remaining = text
        while len(remaining) > max_chars:
            boundary = max(remaining.rfind(" ", 0, max_chars + 1),
                           remaining.rfind("\n", 0, max_chars + 1),
                           remaining.rfind("\t", 0, max_chars + 1))
            if boundary <= 0:
                boundary = max_chars
            end = boundary
            while end < len(remaining) and remaining[end].isspace():
                end += 1
            if end == len(remaining):
                break
            parts.append((remaining[:boundary], remaining[boundary:end]))
            remaining = remaining[end:]
        parts.append((remaining, ""))
        for index, (part, separator) in enumerate(parts):
            units.append(
                Unit(
                    unit_id=block.id if len(parts) == 1 else f"{block.id}#p{index}",
                    block_index=block_index,
                    kind=block.type,
                    text=part,
                    key_hint=block.key_path if block.type == "key_value" else None,
                    part_index=index,
                    part_count=len(parts),
                    separator=separator,
                )
            )
    return units


def _group_units(
    selected: list[Unit],
    all_units: list[Unit],
    *,
    max_chars: int,
    context_chars: int,
) -> list[Chunk]:
    if not selected:
        return []
    position = {unit.unit_id: index for index, unit in enumerate(all_units)}
    groups: list[list[Unit]] = []
    current: list[Unit] = []
    current_size = 0
    for unit in selected:
        size = unit.size()
        # Short localization strings have per-unit JSON overhead even when
        # their source texts are tiny.
        if current and (current_size + size > max_chars or len(current) >= 32):
            groups.append(current)
            current = []
            current_size = 0
        current.append(unit)
        current_size += size
    if current:
        groups.append(current)
    # Build bounded context by walking neighbouring units only as far as needed.
    context = [unit.context_text() for unit in all_units] if context_chars else []

    def nearby(start: int, step: int) -> str:
        pieces: list[str] = []
        size = 0
        while 0 <= start < len(context) and size < context_chars:
            piece = context[start]
            if piece.strip():
                pieces.append(piece[-context_chars:] if step < 0 else piece[:context_chars])
                size += len(piece) + 1
            start += step
        if step < 0:
            return "\n".join(reversed(pieces))[-context_chars:]
        return "\n".join(pieces)[:context_chars]

    chunks: list[Chunk] = []
    for index, group in enumerate(groups):
        first_pos = position.get(group[0].unit_id, 0)
        last_pos = position.get(group[-1].unit_id, len(all_units) - 1)
        before = nearby(first_pos - 1, -1) if context_chars else ""
        after = nearby(last_pos + 1, 1) if context_chars else ""
        chunks.append(
            Chunk(
                index=index,
                units=group,
                context_before=before.strip(),
                context_after=after.strip(),
            )
        )
    return chunks


def build_chunks(blocks: list[Block], settings: TranslationSettings) -> list[Chunk]:
    """Chunk a full document by structural blocks with surrounding context."""
    all_units = build_all_units(blocks, settings.chunk_chars)
    return _group_units(
        all_units,
        all_units,
        max_chars=settings.chunk_chars,
        context_chars=settings.context_chars,
    )


def build_retry_chunks(
    blocks: list[Block], block_indices: list[int], settings: TranslationSettings
) -> list[Chunk]:
    """Build chunks for specific blocks only, keeping context from the full document."""
    wanted = {index for index in block_indices if 0 <= index < len(blocks)}
    all_units = build_all_units(blocks, settings.chunk_chars)
    selected = [unit for unit in all_units if unit.block_index in wanted]
    return _group_units(
        selected,
        all_units,
        max_chars=settings.chunk_chars,
        context_chars=settings.context_chars,
    )


def needs_translation(block: Block) -> bool:
    if not block.translatable or block.type == "code":
        return False
    if block.type == "table":
        return bool(block.rows) and any(cell.strip() for row in block.rows for cell in row)
    return bool((block.text or "").strip())


def translatable_block_indices(blocks: list[Block]) -> list[int]:
    return [index for index, block in enumerate(blocks) if needs_translation(block)]
