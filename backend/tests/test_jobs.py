"""Async tests for job orchestration: cancellation, partial failures, and retry."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app.models import CreateJobRequest, RetryRequest, TranslationSettings
from app.parsers import parse_bytes
from app.services.history import HistoryStore
from app.services.jobs import BatchManager, JobManager
from app.translators.providers import ProviderStore

SECRET = "sk-test-manager-key-123456"


def make_manager(tmp_path: Path) -> JobManager:
    history = HistoryStore(tmp_path / "glossaria.sqlite3")
    providers = ProviderStore(tmp_path / "config.json", env={"DEEPSEEK_API_KEY": SECRET})
    return JobManager(history, providers)


def make_batch_manager(tmp_path: Path) -> tuple[BatchManager, HistoryStore]:
    history = HistoryStore(tmp_path / "glossaria.sqlite3")
    providers = ProviderStore(tmp_path / "config.json", env={"DEEPSEEK_API_KEY": SECRET})
    jobs = JobManager(history, providers)
    return BatchManager(history, providers, None, jobs), history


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


async def wait_until(predicate, timeout: float = 3.0) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError("condition was not met in time")
        await asyncio.sleep(0.02)


@pytest.mark.asyncio
async def test_batch_processes_documents_in_order_and_records_batch_history(tmp_path, monkeypatch):
    manager, history = make_batch_manager(tmp_path)
    gate = asyncio.Event()
    calls: list[str] = []

    async def fake_chat(effective, messages, **kwargs):
        await gate.wait()
        user = json.loads(messages[-1]["content"])
        calls.append(user["units"][0]["text"])
        return translation_reply(messages)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)

    batch = manager.create_batch(
        [
            ("one.md", b"# One\n\nFirst document body."),
            ("two.txt", b"Second document body."),
            ("three.md", b"# Three\n\nThird document body."),
        ],
        settings(),
    )
    await wait_until(lambda: batch.items[0].state == "translating")
    # Only one document may talk to the provider at a time.
    assert batch.items[1].state == "queued"
    assert batch.items[2].state == "queued"
    gate.set()
    finished = await manager.wait(batch.id, timeout=5.0)
    assert finished is not None
    assert batch.status == "completed"
    assert [item.state for item in batch.items] == ["completed", "completed", "completed"]
    assert [item.index for item in batch.items] == [0, 1, 2]

    records = [history.get(item.history_id or "") for item in batch.items]
    assert all(record is not None for record in records)
    assert [record["batch_id"] for record in records] == [batch.id, batch.id, batch.id]
    assert [record["batch_index"] for record in records] == [0, 1, 2]
    assert all(record["status"] == "completed" for record in records)
    assert records[0]["output_blocks"][0]["text"] == "FR: One"
    assert records[1]["output_blocks"][0]["text"].startswith("FR:")
    summary = batch.summary()
    assert summary["total_documents"] == 3
    assert summary["completed_documents"] == 3
    assert summary["failed_documents"] == 0
    assert summary["translated_blocks"] == summary["total_translatable_blocks"]
    assert len(calls) >= 3


@pytest.mark.asyncio
async def test_batch_continues_after_translation_failure_and_retries_failed_documents(
    tmp_path, monkeypatch
):
    manager, history = make_batch_manager(tmp_path)
    poison = {"on": True}

    async def fake_chat(effective, messages, **kwargs):
        user = json.loads(messages[-1]["content"])
        if poison["on"] and any("POISON" in (unit.get("text") or "") for unit in user["units"]):
            return "I am sorry, but I cannot return JSON right now."
        return translation_reply(messages)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)

    long_good = "Opening paragraph " + ("ordinary words " * 60)
    long_bad = "POISON paragraph " + ("ordinary words " * 60)
    long_good_two = "Closing paragraph " + ("ordinary words " * 60)
    batch = manager.create_batch(
        [
            ("a.md", long_good.encode()),
            ("b.md", long_bad.encode()),
            ("c.md", long_good_two.encode()),
        ],
        settings(chunk_chars=400, context_chars=40),
    )
    await manager.wait(batch.id, timeout=5.0)
    assert batch.status == "partial"
    assert [item.state for item in batch.items] == ["completed", "failed", "completed"]
    assert batch.items[1].error
    assert batch.items[0].history_id and batch.items[2].history_id
    assert history.get(batch.items[0].history_id)["status"] == "completed"
    assert history.get(batch.items[2].history_id)["status"] == "completed"
    assert batch.summary()["failed_documents"] == 1

    poison["on"] = False
    retried = manager.retry(batch.id)
    assert retried.status == "running"
    await manager.wait(batch.id, timeout=5.0)
    assert batch.status == "completed"
    assert [item.state for item in batch.items] == ["completed", "completed", "completed"]
    record = history.get(batch.items[1].history_id or "")
    assert record is not None and record["status"] == "completed"
    assert record["output_blocks"][0]["text"].startswith("FR: POISON")
    # Completed documents were not re-translated by the retry.
    assert history.get(batch.items[0].history_id)["batch_id"] == batch.id

    with pytest.raises(Exception, match="no failed documents"):
        manager.retry(batch.id)


@pytest.mark.asyncio
async def test_batch_records_parse_failure_and_continues(tmp_path, monkeypatch):
    manager, history = make_batch_manager(tmp_path)

    async def fake_chat(effective, messages, **kwargs):
        return translation_reply(messages)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)

    batch = manager.create_batch(
        [
            ("broken.pdf", b"this is not a real pdf"),
            ("good.md", b"# Good\n\nTranslatable paragraph."),
        ],
        settings(),
    )
    await manager.wait(batch.id, timeout=5.0)
    assert batch.status == "partial"
    assert batch.items[0].state == "failed"
    assert "PDF" in (batch.items[0].error or "")
    assert batch.items[0].history_id is None
    assert batch.items[1].state == "completed"
    assert batch.items[1].history_id is not None
    assert history.get(batch.items[1].history_id)["status"] == "completed"
    summary = batch.summary()
    assert summary["failed_documents"] == 1
    assert summary["completed_documents"] == 1


@pytest.mark.asyncio
async def test_batch_cancels_individual_item_and_rest_of_queue(tmp_path, monkeypatch):
    manager, _history = make_batch_manager(tmp_path)
    gate = asyncio.Event()

    async def fake_chat(effective, messages, **kwargs):
        await gate.wait()
        return translation_reply(messages)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)

    batch = manager.create_batch(
        [
            ("a.md", b"Alpha paragraph."),
            ("b.md", b"Beta paragraph."),
            ("c.md", b"Gamma paragraph."),
        ],
        settings(),
    )
    await wait_until(lambda: batch.items[0].state == "translating")

    # A queued document can be cancelled without touching the active one.
    await manager.cancel_item(batch.id, batch.items[2].id)
    assert batch.items[2].state == "cancelled"
    assert batch.items[0].state == "translating"

    # Cancelling the active document lets the queue move on to the next one.
    await manager.cancel_item(batch.id, batch.items[0].id)
    assert batch.items[0].state == "cancelled"
    await wait_until(lambda: batch.items[1].state == "translating")

    # Cancelling the queue cancels the active and remaining documents.
    await manager.cancel_batch(batch.id)
    assert batch.status == "cancelled"
    assert [item.state for item in batch.items] == [
        "cancelled",
        "cancelled",
        "cancelled",
    ]

    # Cancelled documents can be retried once the provider is responsive again.
    gate.set()
    manager.retry(batch.id)
    await manager.wait(batch.id, timeout=5.0)
    assert batch.status == "completed"
    assert [item.state for item in batch.items] == ["completed", "completed", "completed"]
