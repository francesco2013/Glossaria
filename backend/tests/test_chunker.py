"""Unit tests for the structure-aware, context-carrying chunker."""

from __future__ import annotations

import pytest

from app.models import Block, TranslationSettings
from app.translators.chunker import (
    build_all_units,
    build_chunks,
    build_retry_chunks,
    needs_translation,
)


def settings(**overrides) -> TranslationSettings:
    values = {
        "provider": "deepseek",
        "target_language": "fr",
        "source_language": "en",
        "chunk_chars": 400,
        "context_chars": 80,
    }
    values.update(overrides)
    return TranslationSettings(**values)


def paragraph(block_id: str, text: str) -> Block:
    return Block(id=block_id, type="paragraph", text=text, translatable=True)


def padded(marker: str, words: int, tail: str = "") -> str:
    return f"{marker} " + ("word " * words) + (f" {tail}" if tail else "")


def test_only_translatable_blocks_become_units_and_code_is_never_sent():
    blocks = [
        Block(id="b0", type="heading", text="A Title", level=1, translatable=True),
        paragraph("b1", "A normal paragraph."),
        Block(id="b2", type="code", text="print('secret code')", translatable=False),
        Block(id="b3", type="table", rows=[["Name", "Role"], ["Ada", "Engineer"]], translatable=True),
        Block(
            id="b4",
            type="subtitle",
            text="Hello there",
            start="00:00:01.000",
            end="00:00:02.500",
            translatable=True,
        ),
        Block(id="b5", type="paragraph", text="   ", translatable=True),  # blank, ignored
        Block(id="b6", type="code", text="x = 1", translatable=True),  # code is always skipped
    ]
    chunks = build_chunks(blocks, settings())
    units = [unit for chunk in chunks for unit in chunk.units]
    ids = [unit.unit_id for unit in units]
    assert "b2" not in ids and "b6" not in ids
    assert "b5" not in ids
    assert ids == ["b0", "b1", "b3", "b4"]
    subtitle_unit = next(unit for unit in units if unit.unit_id == "b4")
    assert subtitle_unit.text == "Hello there"
    # The timestamp fields remain on the block and never leak into the text payload.
    assert "--> " not in (subtitle_unit.text or "")
    assert blocks[4].start == "00:00:01.000" and blocks[4].end == "00:00:02.500"
    # Every translatable block is represented by at least one unit.
    covered = {unit.block_index for unit in units}
    assert covered == {0, 1, 3, 4}


def test_needs_translation_rules():
    assert needs_translation(paragraph("b0", "Hello"))
    assert not needs_translation(Block(id="b0", type="code", text="code", translatable=True))
    assert not needs_translation(Block(id="b0", type="code", text="code", translatable=False))
    assert not needs_translation(Block(id="b0", type="table", rows=[["", " "]], translatable=True))
    assert needs_translation(Block(id="b0", type="table", rows=[["", "x"]], translatable=True))
    assert not needs_translation(Block(id="b0", type="paragraph", text="  ", translatable=True))


def test_chunks_respect_the_character_budget_except_for_a_single_oversized_unit():
    blocks = [
        paragraph("b0", padded("P0", 70)),  # ~353 chars
        paragraph("b1", padded("P1", 70)),
        paragraph("b2", padded("P2", 70)),
        paragraph("b3", padded("P3", 70)),
    ]
    chunks = build_chunks(blocks, settings())
    assert len(chunks) == 4
    for chunk in chunks:
        assert chunk.char_count() <= 400
        assert chunk.units[0].block_index in range(4)
    # No information is lost or repeated.
    assert [unit.unit_id for chunk in chunks for unit in chunk.units] == ["b0", "b1", "b2", "b3"]


def test_multiple_small_blocks_are_grouped_up_to_the_budget():
    blocks = [paragraph(f"b{i}", padded(f"P{i}", 20)) for i in range(6)]  # ~100 chars each
    chunks = build_chunks(blocks, settings())
    assert len(chunks) < len(blocks)
    assert [unit.unit_id for chunk in chunks for unit in chunk.units] == [f"b{i}" for i in range(6)]
    for chunk in chunks:
        assert chunk.char_count() <= 400
        assert chunk.block_indices == [unit.block_index for unit in chunk.units]


def test_context_before_and_after_come_from_neighbouring_units():
    blocks = [
        paragraph("b0", padded("P0", 70, "ALPHA_END")),
        paragraph("b1", "BETA_START " + padded("B1", 70, "BETA_END")),
        paragraph("b2", "GAMMA_START " + padded("G2", 70, "GAMMA_END")),
    ]
    chunks = build_chunks(blocks, settings(context_chars=80))
    assert len(chunks) == 3
    first, middle, last = chunks
    assert first.context_before == ""
    assert first.context_after.startswith("BETA_START")
    assert middle.context_before.endswith("ALPHA_END")
    assert middle.context_before != ""
    assert len(middle.context_before) <= 80
    assert middle.context_after.startswith("GAMMA_START")
    assert len(middle.context_after) <= 80
    assert last.context_after == ""
    assert last.context_before.endswith("BETA_END")
    # Context belongs to other units, never to the chunk being translated.
    assert "BETA_START" in middle.payload()[0]["text"]
    assert "BETA_START" not in middle.context_before
    assert "BETA_START" not in middle.context_after


def test_context_can_be_disabled():
    blocks = [paragraph("b0", padded("P0", 90)), paragraph("b1", padded("P1", 90))]
    chunks = build_chunks(blocks, settings(context_chars=0))
    assert all(chunk.context_before == "" and chunk.context_after == "" for chunk in chunks)


def test_table_is_kept_atomic_when_it_fits_the_budget():
    blocks = [
        Block(
            id="b0",
            type="table",
            rows=[["Name", "Role"], ["Ada", "Engineer"], ["Grace", "Admiral"]],
            translatable=True,
            attrs={"header_rows": 1},
        )
    ]
    units = build_all_units(blocks, 400)
    assert len(units) == 1
    assert units[0].unit_id == "b0"
    assert units[0].kind == "table" and units[0].is_table
    assert units[0].rows == blocks[0].rows
    assert units[0].part_count == 1 and units[0].part_index == 0
    assert units[0].payload()["rows"] == blocks[0].rows
    assert units[0].row_start == 0 and units[0].row_end == 3


def test_large_table_splits_only_between_rows_and_can_be_reassembled():
    rows = [["ID", "Description"]]
    for index in range(6):
        rows.append([f"R{index}", "x" * 180 + f"-row-{index}"])
    blocks = [Block(id="b0", type="table", rows=rows, translatable=True, attrs={"header_rows": 1})]
    table_settings = settings(chunk_chars=400, context_chars=50)
    chunks = build_chunks(blocks, table_settings)
    units = [unit for chunk in chunks for unit in chunk.units]
    assert len(units) > 1, "A table larger than the budget should be split into row groups"
    assert all(unit.kind == "table" for unit in units)
    assert all(unit.block_index == 0 for unit in units)
    assert all(unit.unit_id.startswith("b0#p") for unit in units)
    assert [unit.part_index for unit in units] == list(range(len(units)))
    assert all(unit.part_count == len(units) for unit in units)
    # Every part holds whole rows, parts do not overlap, and no row is lost or reordered.
    flattened: list[list[str]] = []
    cursor = 0
    for unit in units:
        assert unit.rows is not None and len(unit.rows) >= 1
        assert unit.row_start == cursor
        cursor += len(unit.rows)
        assert unit.row_end == cursor
        flattened.extend(unit.rows)
    assert flattened == rows
    # The first data row is kept alongside the header; row order is stable.
    assert units[0].rows[0] == ["ID", "Description"]
    assert units[0].row_end == len(units[0].rows)
    # No chunk exceeds the budget unless it consists of a single oversized unit.
    for chunk in chunks:
        if len(chunk.units) > 1:
            assert chunk.char_count() <= 400
        elif chunk.char_count() > 400:
            assert len(chunk.units[0].rows) == 1


def test_retry_chunks_include_only_requested_blocks_but_keep_context():
    blocks = [
        paragraph("b0", padded("P0", 95, "ZERO_END")),
        paragraph("b1", padded("P1", 70, "ONE_END")),
        paragraph("b2", "TARGET_START " + padded("P2", 70, "TARGET_END")),
        paragraph("b3", padded("P3", 70)),
        Block(id="b4", type="code", text="not translatable", translatable=False),
    ]
    retry_chunks = build_retry_chunks(blocks, [2], settings(context_chars=80))
    units = [unit for chunk in retry_chunks for unit in chunk.units]
    assert [unit.unit_id for unit in units] == ["b2"]
    assert retry_chunks[0].context_before.endswith("ONE_END")
    assert retry_chunks[0].context_before != ""
    assert retry_chunks[0].context_after.startswith("P3")
    assert retry_chunks[0].block_indices == [2]
    # Non-translatable blocks cannot be retried.
    assert build_retry_chunks(blocks, [4], settings()) == []
    # Out-of-range indices are ignored.
    assert build_retry_chunks(blocks, [99], settings()) == []


def test_retry_of_multiple_blocks_and_split_tables():
    rows = [["ID", "Description"]] + [[f"R{i}", "y" * 190] for i in range(4)]
    blocks = [
        paragraph("b0", padded("P0", 70)),
        Block(id="b1", type="table", rows=rows, translatable=True),
        paragraph("b2", padded("P2", 70)),
    ]
    table_chunks = build_retry_chunks(blocks, [1], settings())
    table_units = [unit for chunk in table_chunks for unit in chunk.units]
    assert len(table_units) > 1
    assert all(unit.block_index == 1 for unit in table_units)
    assert [unit.part_index for unit in table_units] == list(range(len(table_units)))
    flattened = [row for unit in table_units for row in (unit.rows or [])]
    assert flattened == rows
    multi_chunks = build_retry_chunks(blocks, [0, 2], settings(context_chars=40))
    multi_units = [unit for chunk in multi_chunks for unit in chunk.units]
    assert [unit.unit_id for unit in multi_units] == ["b0", "b2"]
    assert "b1" not in [unit.unit_id for unit in multi_units]


def test_unit_payload_includes_key_hints_for_localization_values():
    blocks = [
        Block(
            id="b0",
            type="key_value",
            text="Save",
            key_path="buttons.save",
            translatable=True,
        )
    ]
    unit = build_all_units(blocks, 400)[0]
    payload = unit.payload()
    assert payload == {"id": "b0", "type": "key_value", "text": "Save", "key": "buttons.save"}
    assert unit.key_hint == "buttons.save"


def test_empty_document_produces_no_chunks():
    assert build_chunks([], settings()) == []
    assert build_chunks([Block(id="b0", type="code", text="x", translatable=False)], settings()) == []


def test_invalid_chunk_settings_are_rejected():
    with pytest.raises(Exception):
        settings(chunk_chars=100)
    with pytest.raises(Exception):
        settings(context_chars=-1)


def test_oversized_paragraph_preserves_all_text_and_bounds_units():
    source = "A page of extracted prose. " * 150
    units = build_all_units([paragraph("page", source)], 400)
    assert len(units) > 1
    assert all(unit.size() <= 400 for unit in units)
    assert "".join(unit.text + unit.separator for unit in units) == source
    assert all(unit.part_count == len(units) for unit in units)


def test_blank_tables_do_not_generate_translation_units():
    assert not build_all_units([Block(id="empty", type="table", rows=[["", " "]])], 400)


def test_many_short_units_are_bounded_by_count_as_well_as_text_size():
    blocks = [paragraph(f"b{i}", "Hi") for i in range(100)]
    chunks = build_chunks(blocks, settings())
    assert all(len(chunk.units) <= 32 for chunk in chunks)
    assert sum(len(chunk.units) for chunk in chunks) == len(blocks)
