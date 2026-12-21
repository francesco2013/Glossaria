"""Tests for word-weighted, real-time monotonic translation progress."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx

from app.models import Block, CreateJobRequest, RetryRequest, TranslationSettings
from app.parsers.base import RawParse, finalize_document
from app.services.history import HistoryStore
from app.services.jobs import JobManager, initial_output_blocks
from app.translators import providers as providers_module
from app.translators.chunker import Chunk, Unit
from app.translators.engine import TranslationEngine
from app.translators.progress import (
    compute_progress_percent,
    estimate_streamed_words,
)
from app.translators.providers import (
    EffectiveProvider,
    PRESETS,
    ProviderStore,
    chat_completion,
)


def _local_effective() -> EffectiveProvider:
    return EffectiveProvider(
        preset=PRESETS["custom"],
        base_url="http://127.0.0.1:11434/v1",
        model="local-test",
        api_key=None,
    )


def test_estimate_streamed_words_handles_json_tables_and_think_tags():
    assert estimate_streamed_words("<think>Let me translate carefully word by word") == 0

    raw = '<think>reasoning words here</think>{"translations":[{"id":"b0","text":"Bonjour tout le monde'
    assert estimate_streamed_words(raw) == 4

    table_raw = '{"translations":[{"id":"b1","rows":[["Premiere cellule","Deuxieme \\"cellule\\""],["Troisieme'
    assert estimate_streamed_words(table_raw) == 5


def test_compute_progress_percent_word_weighted_and_capped():
    assert (
        compute_progress_percent(
            translated_words=996,
            total_words=1000,
            done_blocks=9,
            total_blocks=10,
            status="running",
        )
        == 99
    )
    assert (
        compute_progress_percent(
            translated_words=1000,
            total_words=1000,
            done_blocks=10,
            total_blocks=10,
            status="running",
        )
        == 100
    )
    assert (
        compute_progress_percent(
            translated_words=0,
            total_words=0,
            done_blocks=0,
            total_blocks=0,
            status="completed",
        )
        == 100
    )
    assert (
        compute_progress_percent(
            translated_words=0,
            total_words=0,
            done_blocks=1,
            total_blocks=4,
            status="running",
        )
        == 25
    )


def test_chat_completion_streaming_sse_and_json_fallback(monkeypatch):
    seen_streams: list[bool] = []
    deltas: list[str] = []

    def sse_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_streams.append(bool(body.get("stream")))
        ev1 = json.dumps({"choices": [{"delta": {"content": '{"translations":'}, "finish_reason": None}]})
        ev2 = json.dumps({"choices": [{"delta": {"content": '[{"id":"b0","text":"Salut"}]}'}, "finish_reason": "stop"}]})
        sse = f"data: {ev1}\n\ndata: {ev2}\n\ndata: [DONE]\n\n"
        return httpx.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    monkeypatch.setattr(providers_module, "_transport_override", httpx.MockTransport(sse_handler))

    async def collect(piece: str) -> None:
        deltas.append(piece)

    result = asyncio.run(
        chat_completion(
            _local_effective(),
            [{"role": "user", "content": "hi"}],
            on_delta=collect,
        )
    )
    assert seen_streams == [True]
    assert len(deltas) == 2
    assert '"Salut"' in result

    def json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Bonjour"}, "finish_reason": "stop"}]},
        )

    monkeypatch.setattr(providers_module, "_transport_override", httpx.MockTransport(json_handler))
    fallback = asyncio.run(
        chat_completion(
            _local_effective(),
            [{"role": "user", "content": "hi"}],
            on_delta=collect,
        )
    )
    assert fallback == "Bonjour"


def test_engine_emits_monotonic_word_weighted_streaming_progress(monkeypatch):
    heading = Block(id="b0", type="heading", text="Short title here", translatable=True)
    body_text = " ".join(f"parola{i}" for i in range(100))
    body = Block(id="b1", type="paragraph", text=body_text, translatable=True)
    code = Block(id="b2", type="code", text=" ".join(f"code{i}" for i in range(50)), translatable=False)
    blocks = [heading, body, code]
    output = initial_output_blocks(blocks)
    settings = TranslationSettings(
        source_language="it",
        target_language="fr",
        style="natural",
        provider="custom",
        model="local-test",
        max_chunk_chars=400,
    )
    chunks = [
        Chunk(index=0, units=[Unit(unit_id="b0", block_index=0, kind="heading", text=heading.text)]),
        Chunk(index=1, units=[Unit(unit_id="b1", block_index=1, kind="paragraph", text=body.text)]),
    ]

    events: list[dict] = []
    recorded_words: list[int] = []

    async def fake_chat(effective, messages, **kwargs):
        on_delta = kwargs.get("on_delta")
        units = json.loads(messages[-1]["content"])["units"]
        payload = {
            "translations": [
                {"id": u["id"], "text": " ".join(f"mot{i}" for i in range(len(u["text"].split())))}
                for u in units
            ]
        }
        raw = json.dumps(payload)
        if on_delta is not None:
            step = max(1, len(raw) // 5)
            for pos in range(0, len(raw), step):
                await on_delta(raw[pos : pos + step])
        return raw

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)

    async def emit(ev: dict) -> None:
        events.append(ev)

    async def persist() -> None:
        pass

    engine = TranslationEngine(
        blocks=blocks,
        output_blocks=output,
        settings=settings,
        effective=_local_effective(),
        detected_language="it",
        emit=emit,
        on_progress=persist,
        on_word_progress=recorded_words.append,
        stream_throttle_seconds=0.0,
    )
    asyncio.run(engine.run(chunks))

    assert all(e.get("total_translatable_words") == 103 for e in events if "total_translatable_words" in e)

    progress_events = [e for e in events if e["type"] == "progress"]
    assert len(progress_events) >= 2
    word_series = [e["translated_words"] for e in events if "translated_words" in e]
    assert word_series == sorted(word_series)
    assert word_series[-1] == 103

    first_block_ev = next(e for e in events if e["type"] == "block" and e["block_index"] == 0)
    assert first_block_ev["translated_words"] == 3
    assert first_block_ev["progress_percent"] == 3

    for ev in progress_events:
        if ev["translated_blocks"] < ev["total_translatable_blocks"]:
            assert ev["progress_percent"] <= 99

    last_done = [e for e in events if e["type"] == "chunk_done"][-1]
    assert last_done["translated_words"] == 103
    assert last_done["progress_percent"] == 100


def test_retry_preserves_word_count_without_double_counting(tmp_path: Path, monkeypatch):
    doc = finalize_document(
        RawParse(
            blocks=[
                Block(id="b0", type="paragraph", text="uno due tre quattro cinque", translatable=True),
                Block(id="b1", type="paragraph", text="sei sette otto nove dieci undici dodici tredici quattordici quindici", translatable=True),
            ]
        ),
        format_key="txt",
        filename="sample.txt",
    )
    history = HistoryStore(tmp_path / "history.db")
    providers = ProviderStore(tmp_path / "providers.json", env={})
    providers.update("custom", base_url="http://127.0.0.1:11434/v1", model="local-test")
    manager = JobManager(history=history, providers=providers)

    fail_second = {"on": True}

    async def fake_chat(effective, messages, **kwargs):
        units = json.loads(messages[-1]["content"])["units"]
        translations = []
        for u in units:
            if fail_second["on"] and u["id"] == "b1":
                continue
            translations.append({"id": u["id"], "text": f"FR:{u['text']}"})
        return json.dumps({"translations": translations})

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)

    async def run_flow():
        job = manager.create_job(
            CreateJobRequest(
                document=doc,
                settings=TranslationSettings(
                    source_language="it",
                    target_language="fr",
                    style="natural",
                    provider="custom",
                    model="local-test",
                ),
            )
        )
        assert job.task is not None
        await job.task
        summary_partial = job.summary()
        assert summary_partial["status"] == "partial"
        assert summary_partial["translated_words"] == 5
        assert summary_partial["total_translatable_words"] == 15
        assert summary_partial["progress_percent"] == 33

        fail_second["on"] = False
        retried = manager.retry(job.id, RetryRequest())
        assert retried.task is not None
        await retried.task
        summary_done = retried.summary()
        assert summary_done["status"] == "completed"
        assert summary_done["translated_words"] == 15
        assert summary_done["total_translatable_words"] == 15
        assert summary_done["progress_percent"] == 100

    asyncio.run(run_flow())
