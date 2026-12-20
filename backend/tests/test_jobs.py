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
@pytest.mark.parametrize("saved_title, extra_heading", [
    (None, False),
    ("  FR: First   Title  ", False),
    ("Collection entry", True),
])
async def test_combined_export_reuses_opening_title(tmp_path, monkeypatch, saved_title, extra_heading):
    import pymupdf

    from app.exporters import export_document

    manager, history = make_batch_manager(tmp_path)

    async def fake_chat(effective, messages, **kwargs):
        return translation_reply(messages)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)
    batch = manager.create_batch([
        ("first.md", b"# First Title\n\nFirst body.\n\n## Later heading\n\nLast body."),
        ("second.txt", b"Second body."),
    ], settings())
    await manager.wait(batch.id, timeout=5.0)
    assert batch.status == "completed"
    if saved_title:
        history.update(batch.items[0].history_id, title=saved_title)

    document, outputs = manager.combined_export(batch.id)
    assert [block.text for block in document.blocks if block.type == "heading"] == (
        ([saved_title.strip()] if extra_heading else [])
        + ["First Title", "Later heading", "second"]
    )
    assert len({block.id for block in document.blocks}) == len(document.blocks)
    assert document.metadata.block_count == len(document.blocks)
    for kind in ("md", "pdf"):
        data = export_document(kind, document, outputs, target_language="fr")[0]
        if kind == "pdf":
            with pymupdf.open(stream=data, filetype="pdf") as pdf:
                text = " ".join(page.get_text() for page in pdf)
        else:
            text = data.decode()
        assert text.count("FR: First Title") == 1
        assert text.count("FR: Later heading") == 1
        assert text.index("FR: First Title") < text.index("FR: First body.") < text.index("FR: Second body.")
        assert "# First Title" not in text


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
    assert retried.current_index == 2
    assert retried.current_item_id == batch.items[1].id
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


@pytest.mark.asyncio
async def test_missing_unit_is_retried_without_retranslating_valid_neighbours(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    calls = []

    async def fake_chat(effective, messages, **kwargs):
        units = json.loads(messages[-1]["content"])["units"]
        calls.append([unit["id"] for unit in units])
        response = json.loads(translation_reply(messages))
        if len(calls) == 1:
            response["translations"].pop(1)
        return json.dumps(response)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)
    job = manager.create_job(CreateJobRequest(
        document=markdown_doc("One paragraph.\n\nTwo paragraphs.\n\nThree paragraphs."),
        settings=settings(),
    ))
    await manager.wait(job.id)
    assert job.status == "completed"
    assert len(calls) == 2
    assert len(calls[0]) == 3
    assert calls[1] == [calls[0][1]]
    assert all(block.status == "done" for block in job.output_blocks)


@pytest.mark.asyncio
async def test_cancel_before_worker_starts_is_persisted(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)

    async def fake_chat(*args, **kwargs):
        pytest.fail("A cancelled job must not contact the provider")

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)
    job = manager.create_job(CreateJobRequest(document=markdown_doc("Hello."), settings=settings()))
    await manager.cancel(job.id)
    await manager.wait(job.id)
    assert job.status == "cancelled"
    assert manager.history.get(job.id)["status"] == "cancelled"


@pytest.mark.asyncio
async def test_context_limit_recovers_by_splitting_chunk(tmp_path, monkeypatch):
    from app.translators.providers import ProviderCapacityError

    manager = make_manager(tmp_path)

    async def fake_chat(effective, messages, **kwargs):
        units = json.loads(messages[-1]["content"])["units"]
        if len(units) > 1:
            raise ProviderCapacityError("Context window exceeded.", status=400)
        return translation_reply(messages)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)
    job = manager.create_job(CreateJobRequest(
        document=markdown_doc("One paragraph.\n\nTwo paragraphs.\n\nThree paragraphs."),
        settings=settings(),
    ))
    await manager.wait(job.id)
    assert job.status == "completed"
    assert all(block.status == "done" for block in job.output_blocks)


@pytest.mark.asyncio
async def test_long_text_parts_are_reassembled_as_one_block(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    sizes = []

    async def echo(effective, messages, **kwargs):
        units = json.loads(messages[-1]["content"])["units"]
        sizes.extend(len(unit["text"]) for unit in units)
        return json.dumps({"translations": units})

    monkeypatch.setattr("app.translators.engine.chat_completion", echo)
    document = markdown_doc("Long PDF-like prose. " * 120)
    job = manager.create_job(CreateJobRequest(document=document, settings=settings(chunk_chars=400)))
    await manager.wait(job.id)
    assert job.status == "completed"
    assert len(sizes) > 1 and max(sizes) <= 400
    assert len(job.output_blocks) == 1
    assert job.output_blocks[0].text == document.blocks[0].text


@pytest.mark.asyncio
async def test_local_jobs_share_inference_backpressure(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    active = maximum = 0

    async def fake_chat(effective, messages, **kwargs):
        nonlocal active, maximum
        active += 1
        maximum = max(maximum, active)
        try:
            await asyncio.sleep(0.03)
            return translation_reply(messages)
        finally:
            active -= 1

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)
    jobs = [
        manager.create_job(CreateJobRequest(
            document=markdown_doc(f"Document {index}."),
            settings=settings(provider="custom"),
        ))
        for index in range(2)
    ]
    await asyncio.gather(*(manager.wait(job.id) for job in jobs))
    assert maximum == 1
    assert all(job.status == "completed" for job in jobs)


@pytest.mark.asyncio
async def test_truncated_reply_keeps_complete_entries_and_only_retries_missing_units(tmp_path, monkeypatch):
    manager = make_manager(tmp_path)
    calls = []

    async def fake_chat(effective, messages, **kwargs):
        units = json.loads(messages[-1]["content"])["units"]
        calls.append([unit["id"] for unit in units])
        response = json.loads(translation_reply(messages))
        if len(calls) == 1:
            first, second = response["translations"][:2]
            # The output limit cut off the second object, after a valid first translation.
            return '{"translations":[' + json.dumps(first) + ',{"id":' + json.dumps(second["id"]) + ',"text":"cut'
        return json.dumps(response)

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)
    job = manager.create_job(CreateJobRequest(
        document=markdown_doc("One paragraph.\n\nTwo paragraphs.\n\nThree paragraphs."),
        settings=settings(),
    ))
    await manager.wait(job.id)
    assert job.status == "completed"
    assert calls[0] == ["b0", "b1", "b2"]
    assert sorted(unit for call in calls[1:] for unit in call) == ["b1", "b2"]
    assert all(block.text.startswith("FR:") for block in job.output_blocks)


def test_partial_reply_rejects_duplicate_and_mismatched_unit_ids():
    from app.translators.chunker import Unit
    from app.translators.prompts import parse_translations

    units = [Unit("b0", 0, "paragraph", text="Hello"), Unit("b1", 1, "paragraph", text="Bye")]
    reply = json.dumps({"translations": [
        {"id": "b0", "text": "Bonjour"},
        {"id": "b0", "text": "Wrong"},
        {"id": "b1", "text": "Au revoir"},
    ]})
    assert parse_translations(reply, units, allow_partial=True) == {"b1": {"text": "Au revoir"}}
    wrong = json.dumps({"id": "b1", "text": "Au revoir"})
    assert parse_translations(wrong, units[:1], allow_partial=True) == {}
