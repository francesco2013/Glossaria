"""Async tests for job orchestration: cancellation, partial failures, and retry."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.models import CreateJobRequest, RetryRequest, TranslationSettings
from app.parsers import parse_bytes
from app.services.history import HistoryStore
from app.services.jobs import JobManager
from app.translators.providers import ProviderStore

SECRET = "sk-test-manager-key-123456"


def make_manager(tmp_path: Path) -> JobManager:
    history = HistoryStore(tmp_path / "glossaria.sqlite3")
    providers = ProviderStore(tmp_path / "config.json", env={"DEEPSEEK_API_KEY": SECRET})
    return JobManager(history, providers)


def markdown_doc(text: str):
    return parse_bytes(text.encode(), "doc.md")


def settings(**overrides) -> TranslationSettings:
    values = {"provider": "deepseek", "target_language": "fr", "source_language": "en"}
    values.update(overrides)
    return TranslationSettings(**values)


def translation_reply(messages, *, prefix: str = "FR:") -> str:
    user = json.loads(messages[-1]["content"])
    translations = []
    for unit in user["units"]:
        if "rows" in unit:
            translations.append(
                {
                    "id": unit["id"],
                    "rows": [[(f"{prefix}{cell}" if cell else "") for cell in row] for row in unit["rows"]],
                }
            )
        else:
            translations.append({"id": unit["id"], "text": f"{prefix} {unit['text']}"})
    return json.dumps({"translations": translations})


@pytest.mark.asyncio
async def test_cancel_marks_unfinished_blocks_and_retry_completes_the_job(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    gate = asyncio.Event()

    async def fake_chat(effective, messages, **kwargs):
        await gate.wait()
        return translation_reply(messages)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)

    doc = markdown_doc(
        "# Heading\n\nFirst paragraph to translate.\n\n- item one\n- item two\n\n"
        "| A | B |\n|---|---|\n| 1 | 2 |\n\n```python\nprint('kept')\n```\n"
    )
    job = manager.create_job(CreateJobRequest(document=doc, settings=settings()))
    await asyncio.sleep(0.05)
    assert job.status == "running"
    await manager.cancel(job.id)
    finished = await manager.wait(job.id, timeout=3.0)
    assert finished is not None
    assert job.status == "cancelled"
    assert job.error is None

    statuses = [block.status for block in job.output_blocks]
    assert statuses[-1] == "kept"  # code is never translated
    assert all(status == "cancelled" for status in statuses[:-1])
    record = manager.history.get(job.id)
    assert record is not None and record["status"] == "cancelled"
    assert [b["status"] for b in record["output_blocks"]][:-1] == ["cancelled"] * (len(statuses) - 1)

    # Retrying with no explicit indices picks up every unfinished block.
    gate.set()
    manager.retry(job.id, RetryRequest())
    finished = await manager.wait(job.id, timeout=3.0)
    assert finished is not None and job.status == "completed"
    assert all(block.status == "done" for block in job.output_blocks[:-1])
    assert job.output_blocks[0].text == "FR: Heading"
    assert job.output_blocks[1].text.startswith("FR: First paragraph")
    table = job.output_blocks[4]
    assert table.rows == [["FR:A", "FR:B"], ["FR:1", "FR:2"]]
    record = manager.history.get(job.id)
    assert record is not None and record["status"] == "completed"
    assert "no key" not in (record.get("error") or "").lower()


@pytest.mark.asyncio
async def test_failed_chunk_marks_only_its_blocks_and_retry_block_finishes(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    fail = {"poison": True}

    async def fake_chat(effective, messages, **kwargs):
        user = json.loads(messages[-1]["content"])
        units = user["units"]
        if fail["poison"] and any("POISON" in (unit.get("text") or "") for unit in units):
            return "I am sorry, but I cannot return JSON right now."
        return translation_reply(messages)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)

    good_a = "Alpha paragraph " + ("word " * 70)
    poison = "POISON paragraph " + ("word " * 70)
    good_b = "Beta paragraph " + ("word " * 70)
    doc = markdown_doc(f"{good_a}\n\n{poison}\n\n{good_b}\n")
    job = manager.create_job(
        CreateJobRequest(document=doc, settings=settings(chunk_chars=400, context_chars=40))
    )
    finished = await manager.wait(job.id, timeout=3.0)
    assert finished is not None
    assert job.status == "partial"
    statuses = [block.status for block in job.output_blocks]
    assert statuses[0] == "done"
    assert statuses[1] == "error"
    assert statuses[2] == "done"
    assert job.output_blocks[1].error
    assert job.output_blocks[0].text.startswith("FR: Alpha")
    assert job.output_blocks[2].text.startswith("FR: Beta")
    record = manager.history.get(job.id)
    assert record is not None and record["status"] == "partial"

    # Retry only the failed block; the model now returns valid JSON.
    fail["poison"] = False
    manager.retry(job.id, RetryRequest(block_indices=[1]))
    await manager.wait(job.id, timeout=3.0)
    assert job.status == "completed"
    assert job.output_blocks[1].status == "done"
    assert job.output_blocks[1].text.startswith("FR: POISON paragraph")
    assert job.output_blocks[0].text.startswith("FR: Alpha")  # untouched blocks keep their translation
    record = manager.history.get(job.id)
    assert record is not None and record["status"] == "completed"


@pytest.mark.asyncio
async def test_retry_rejects_invalid_or_non_translatable_blocks(tmp_path, monkeypatch):
    from app.services.jobs import JobError

    manager = make_manager(tmp_path)
    fail_tables = {"on": True}

    async def fake_chat(effective, messages, **kwargs):
        user = json.loads(messages[-1]["content"])
        # Make the table fail so there is an unfinished block that can be retried.
        if fail_tables["on"] and any("rows" in unit for unit in user["units"]):
            return "not-json"
        return translation_reply(messages)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)
    doc = markdown_doc("Intro paragraph.\n\n```python\nprint('x')\n```\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
    job = manager.create_job(CreateJobRequest(document=doc, settings=settings()))
    await manager.wait(job.id, timeout=3.0)
    assert job.status == "partial"
    table_index = next(i for i, block in enumerate(doc.blocks) if block.type == "table")
    code_index = next(i for i, block in enumerate(doc.blocks) if block.type == "code")
    assert job.output_blocks[table_index].status == "error"
    assert job.output_blocks[code_index].status == "kept"

    with pytest.raises(JobError, match="Invalid block index"):
        manager.retry(job.id, RetryRequest(block_indices=[999]))
    with pytest.raises(JobError, match="not translatable"):
        manager.retry(job.id, RetryRequest(block_indices=[code_index]))

    # A default retry picks up only the failed table block.
    fail_tables["on"] = False
    manager.retry(job.id, RetryRequest())
    await manager.wait(job.id, timeout=3.0)
    assert job.status == "completed"
    assert job.output_blocks[table_index].status == "done"
    assert job.output_blocks[table_index].rows == [["FR:A", "FR:B"], ["FR:1", "FR:2"]]
    # Code stays untouched.
    assert job.output_blocks[code_index].text == "print('x')"
    assert job.output_blocks[code_index].status == "kept"

    with pytest.raises(JobError, match="already translated"):
        manager.retry(job.id, RetryRequest())
