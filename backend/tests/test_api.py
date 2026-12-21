"""API-level integration tests with a mocked OpenAI-compatible upstream."""

from __future__ import annotations

import io
import json
import os
import stat
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.history import HistoryStore
from app.translators import providers as providers_module
from app.translators.providers import ProviderStore

SECRET = "sk-api-test-secret-key-987654321"


class MockProvider:
    """A tiny in-process OpenAI-compatible upstream."""

    def __init__(self) -> None:
        self.fail_poison = True
        self.fatal = False
        self.chat_calls = 0
        self.models_calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET" and path.endswith("/models"):
            self.models_calls += 1
            return httpx.Response(200, json={"data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]})
        if not path.endswith("/chat/completions"):
            return httpx.Response(404, json={"error": {"message": "not found"}})
        self.chat_calls += 1
        if self.fatal:
            return httpx.Response(401, json={"error": {"message": "invalid api key"}})
        payload = json.loads(request.content or b"{}")
        messages = payload.get("messages") or []
        content = messages[-1].get("content", "") if messages else ""
        try:
            user = json.loads(content)
        except Exception:
            user = None
        if not isinstance(user, dict) or not isinstance(user.get("units"), list):
            return self._response("OK")
        units = user["units"]
        if self.fail_poison and any("POISON_PILL" in (unit.get("text") or "") for unit in units):
            return self._response("This is not JSON, sorry.")
        translations = []
        for unit in units:
            if "rows" in unit:
                translations.append(
                    {
                        "id": unit["id"],
                        "rows": [["FR:" + cell if cell else "" for cell in row] for row in unit["rows"]],
                    }
                )
            else:
                translations.append({"id": unit["id"], "text": "FR: " + unit["text"]})
        return self._response(json.dumps({"translations": translations}))

    @staticmethod
    def _response(content: str) -> httpx.Response:
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": content}, "finish_reason": "stop"}]},
        )


@pytest.fixture
def mock_provider(monkeypatch) -> MockProvider:
    provider = MockProvider()
    monkeypatch.setattr(providers_module, "_transport_override", httpx.MockTransport(provider))
    return provider


def _client(tmp_path: Path, *, env: dict[str, str], monkeypatch=None) -> TestClient:
    history = HistoryStore(tmp_path / "glossaria.sqlite3")
    provider_store = ProviderStore(tmp_path / "config.json", env=env)
    app = create_app(history, provider_store)
    return TestClient(app)


@pytest.fixture
def api_client(tmp_path: Path, mock_provider: MockProvider):
    with _client(tmp_path, env={"DEEPSEEK_API_KEY": SECRET}) as client:
        yield client


@pytest.fixture
def api_client_without_key(tmp_path: Path, mock_provider: MockProvider):
    with _client(tmp_path, env={}) as client:
        yield client


def read_events(client: TestClient, job_id: str) -> list[dict]:
    events: list[dict] = []
    with client.stream("GET", f"/api/jobs/{job_id}/events?after=0") as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            events.append(event)
            if event.get("type") == "done":
                break
    assert events and events[-1]["type"] == "done"
    return events


def job_settings(**overrides) -> dict:
    values = {
        "provider": "deepseek",
        "target_language": "fr",
        "source_language": "auto",
        "style": "natural",
        "glossary": [],
    }
    values.update(overrides)
    return values


def start_job(client: TestClient, document: dict, **overrides) -> str:
    response = client.post("/api/jobs", json={"document": document, "settings": job_settings(**overrides)})
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "running"
    return response.json()["job_id"]


SAMPLE_MARKDOWN = (
    "# Heading\n\n"
    "This is the first paragraph, written in English for translation testing.\n\n"
    "- bullet one\n- bullet two\n\n"
    "| Col A | Col B |\n| --- | --- |\n| alpha | beta |\n\n"
    "```python\nprint('keep me')\n```\n"
)


def parse_markdown(client: TestClient, markdown: str = SAMPLE_MARKDOWN) -> dict:
    response = client.post("/api/parse", data={"text": markdown, "format_hint": "auto"})
    assert response.status_code == 200, response.text
    return response.json()


# ---------------------------------------------------------------------------
# Meta endpoints
# ---------------------------------------------------------------------------


def test_health_languages_and_formats(api_client: TestClient):
    assert api_client.get("/api/health").json()["status"] == "ok"
    languages = api_client.get("/api/languages").json()
    assert len(languages["languages"]) >= 50
    assert {"code": "es", "name": "Spanish", "native": "Español"}.items() <= languages["languages"][0].items() or any(
        language["code"] == "es" for language in languages["languages"]
    )
    assert [style["id"] for style in languages["styles"]] == ["natural", "formal", "technical", "literary", "concise"]
    formats = api_client.get("/api/formats").json()
    assert {item["id"] for item in formats["exports"]} == {
        "docx", "odt", "pptx", "pdf", "epub", "md", "txt", "html", "json",
        "yaml", "po", "rtf", "image", "srt", "vtt", "xlsx", "csv",
    }
    assert "pdf" in formats["registered_parsers"] and "image" in formats["registered_parsers"]
    assert formats["defaults"]["srt"] == "srt"
    assert formats["defaults"]["yaml"] == "yaml"
    assert formats["defaults"]["epub"] == "epub"
    assert formats["defaults"]["pdf"] == "pdf"


# ---------------------------------------------------------------------------
# First-run setup
# ---------------------------------------------------------------------------


def test_setup_guide_state_and_completion_are_persisted(api_client: TestClient, tmp_path: Path):
    initial = api_client.get("/api/setup")
    assert initial.status_code == 200
    state = initial.json()
    assert state["completed"] is False
    assert state["data_dir"] == str(tmp_path.resolve())
    assert state["config_file"] == str((tmp_path / "config.json").resolve())
    assert state["database_file"] == str((tmp_path / "glossaria.sqlite3").resolve())

    completed = api_client.post("/api/setup/complete")
    assert completed.status_code == 200
    assert completed.json()["completed"] is True
    assert completed.json()["data_dir"] == state["data_dir"]
    # Completion is persisted on disk and survives provider updates.
    api_client.put("/api/providers/deepseek", json={"model": "deepseek-reasoner"})
    assert api_client.get("/api/setup").json()["completed"] is True
    assert api_client.get("/api/providers").json()["onboarding_completed"] is True
    raw = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert raw["onboarding_completed"] is True
    # Completing setup is idempotent and never returns a saved API key.
    api_client.put("/api/providers/deepseek", json={"api_key": SECRET})
    again = api_client.post("/api/setup/complete")
    assert again.status_code == 200
    assert again.json()["completed"] is True
    assert SECRET not in again.text
    assert SECRET not in api_client.get("/api/setup").text


# ---------------------------------------------------------------------------
# Parsing endpoint
# ---------------------------------------------------------------------------


def test_parse_endpoint_handles_pasted_text_and_uploads(api_client: TestClient):
    pasted = api_client.post(
        "/api/parse",
        data={"text": "Hello world. This is a simple paragraph with no structure markers at all.\n\nA second plain paragraph follows.", "format_hint": "auto"},
    )
    assert pasted.status_code == 200
    document = pasted.json()
    assert document["format"] == "txt"
    assert [block["type"] for block in document["blocks"]] == ["paragraph", "paragraph"]
    assert document["detected_language"] == "en"
    assert document["detected_language_confidence"] is not None
    assert 0 < document["detected_language_confidence"] <= 1
    assert document["metadata"]["word_count"] > 0

    markdown = api_client.post("/api/parse", data={"text": "# A heading\n\nSome **bold** text.", "format_hint": "markdown"})
    assert markdown.status_code == 200 and markdown.json()["format"] == "md"
    assert markdown.json()["blocks"][0]["type"] == "heading"

    upload = api_client.post(
        "/api/parse",
        files={"file": ("notes.csv", b"Name,Score\nAda,10\nGrace,9\n", "text/csv")},
    )
    assert upload.status_code == 200
    uploaded = upload.json()
    assert uploaded["format"] == "csv"
    assert uploaded["filename"] == "notes.csv"
    assert uploaded["blocks"][0]["type"] == "table"
    assert uploaded["blocks"][0]["rows"][1] == ["Ada", "10"]
    assert uploaded["metadata"]["format_label"] == "CSV spreadsheet"


def test_parse_endpoint_returns_clear_errors(api_client: TestClient):
    assert api_client.post("/api/parse").status_code == 400
    assert api_client.post("/api/parse", data={"text": "   "}).status_code == 400
    unsupported = api_client.post("/api/parse", files={"file": ("archive.zip", b"PK\x03\x04data", "application/zip")})
    assert unsupported.status_code == 415
    assert "Unsupported file type" in unsupported.json()["detail"]
    corrupt = api_client.post("/api/parse", files={"file": ("broken.pdf", b"not a pdf at all", "application/pdf")})
    assert corrupt.status_code == 422
    assert "PDF" in corrupt.json()["detail"]
    empty = api_client.post("/api/parse", files={"file": ("empty.txt", b"", "text/plain")})
    assert empty.status_code == 400
    bad_hint = api_client.post("/api/parse", data={"text": "Hello there.", "format_hint": "docx"})
    assert bad_hint.status_code == 400
    # Path components in an uploaded filename are stripped before being reported.
    upload = api_client.post(
        "/api/parse",
        files={"file": ("../../evil/../folder/notes.txt", b"A safe little text file.", "text/plain")},
    )
    assert upload.status_code == 200
    assert upload.json()["filename"] == "notes.txt"


# ---------------------------------------------------------------------------
# Provider endpoints and secrets
# ---------------------------------------------------------------------------


def test_provider_endpoints_mask_keys_and_never_return_them(api_client: TestClient, mock_provider: MockProvider, tmp_path: Path):
    initial = api_client.get("/api/providers").json()
    assert initial["active_provider"] == "deepseek"
    assert SECRET not in api_client.get("/api/providers").text
    deepseek = next(provider for provider in initial["providers"] if provider["id"] == "deepseek")
    assert deepseek["has_api_key"] is True  # from the environment
    assert deepseek["key_origin"] == "environment"
    assert deepseek["api_key_masked"].endswith(SECRET[-4:])
    assert mock_provider.models_calls == 0  # no outbound calls just from listing providers

    saved = api_client.put(
        "/api/providers/deepseek",
        json={"api_key": "sk-saved-secret-key-55556666", "model": "deepseek-reasoner"},
    )
    assert saved.status_code == 200
    assert "sk-saved-secret-key-55556666" not in saved.text
    info = next(provider for provider in saved.json()["providers"] if provider["id"] == "deepseek")
    assert info["api_key_masked"] == "••••••••6666"
    assert info["key_origin"] == "config"
    assert info["model"] == "deepseek-reasoner"
    assert info["configured"] is True
    # The local config contains the key, and it is only readable by the owner.
    config_path = tmp_path / "config.json"
    assert "sk-saved-secret-key-55556666" in config_path.read_text(encoding="utf-8")
    if os.name != "nt":
        assert stat.S_IMODE(config_path.stat().st_mode) == 0o600

    # Model listing goes through the mock provider.
    models = api_client.post("/api/providers/deepseek/models", json={})
    assert models.status_code == 200
    assert models.json()["source"] == "live"
    assert models.json()["models"] == ["deepseek-chat", "deepseek-reasoner"]
    assert mock_provider.models_calls == 1

    tested = api_client.post("/api/providers/deepseek/test", json={})
    assert tested.status_code == 200
    assert tested.json()["ok"] is True
    assert tested.json()["models_count"] == 2
    assert "sk-saved-secret-key-55556666" not in tested.text

    # A draft key for a connection test is used but never saved or echoed.
    draft = api_client.post(
        "/api/providers/deepseek/test",
        json={"api_key": "sk-draft-test-key-77778888", "model": "deepseek-reasoner"},
    )
    assert draft.status_code == 200 and draft.json()["ok"] is True
    assert "sk-draft-test-key-77778888" not in draft.text
    assert "sk-draft-test-key-77778888" not in config_path.read_text(encoding="utf-8")

    cleared = api_client.put("/api/providers/deepseek", json={"clear_api_key": True})
    assert cleared.status_code == 200
    info = next(provider for provider in cleared.json()["providers"] if provider["id"] == "deepseek")
    assert info["key_origin"] == "environment"  # falls back to the env key
    assert info["has_api_key"] is True
    assert "sk-saved-secret-key-55556666" not in config_path.read_text(encoding="utf-8")


def test_provider_validation_errors_do_not_echo_api_keys(api_client: TestClient):
    secret = "sk-should-never-be-echoed-123"
    response = api_client.put("/api/providers/deepseek", json={"api_key": [secret]})
    assert response.status_code == 422
    assert secret not in response.text
    assert "api_key" in response.text
    response = api_client.post("/api/providers/deepseek/test", json={"api_key": {"nested": secret}})
    assert response.status_code == 422
    assert secret not in response.text

    invalid_url = api_client.put("/api/providers/custom", json={"base_url": "ftp://localhost:11434"})
    assert invalid_url.status_code == 400
    assert "http" in invalid_url.json()["detail"].lower()
    fixed_url = api_client.put("/api/providers/deepseek", json={"base_url": "https://proxy.example/v1"})
    assert fixed_url.status_code == 400
    empty_model = api_client.put("/api/providers/deepseek", json={"model": "  "})
    assert empty_model.status_code == 400
    # Unknown providers on test/models routes are 404; on update/activate they are validation errors.
    assert api_client.post("/api/providers/nope/test", json={}).status_code == 404
    assert api_client.post("/api/providers/nope/models", json={}).status_code == 404
    assert api_client.put("/api/providers/nope", json={"model": "x"}).status_code == 400
    assert api_client.post("/api/providers/nope/activate").status_code == 400


def test_provider_activation_models_fallback_and_auth_failure(api_client: TestClient, mock_provider: MockProvider):
    activated = api_client.post("/api/providers/custom/activate")
    assert activated.status_code == 200
    assert activated.json()["active_provider"] == "custom"
    assert next(p for p in activated.json()["providers"] if p["id"] == "custom")["active"] is True
    # The custom provider is already configured without a key; its models endpoint is reachable.
    custom_models = api_client.post("/api/providers/custom/models", json={})
    assert custom_models.status_code == 200 and custom_models.json()["source"] == "live"

    # Remove the env key from the picture by saving an invalid one? Instead, use a fresh no-key client
    # for the "key required" fallback path.
    mock_provider.fatal = True
    failed = api_client.post("/api/providers/deepseek/test", json={})
    assert failed.status_code == 200
    body = failed.json()
    assert body["ok"] is False
    assert "rejected the API key" in body["message"]
    assert SECRET not in json.dumps(body)


def test_models_endpoint_falls_back_when_no_key_is_available(api_client_without_key: TestClient):
    response = api_client_without_key.post("/api/providers/deepseek/models", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["source"] == "fallback"
    assert "deepseek-chat" in body["models"]
    assert "API key" in (body["warning"] or "")
    test = api_client_without_key.post("/api/providers/deepseek/test", json={})
    assert test.status_code == 200 and test.json()["ok"] is False
    assert "No API key" in test.json()["message"]


def test_local_provider_uses_cold_start_env_defaults_and_live_models(
    tmp_path: Path, mock_provider: MockProvider
):
    env = {
        "GLOSSARIA_STRATA_URL": "http://192.0.2.10:8090",
        "GLOSSARIA_STRATA_MODEL": "example-local-model",
        "GLOSSARIA_STRATA_LABEL": "Desk GPU",
    }
    with _client(tmp_path, env=env) as client:
        state = client.get("/api/providers").json()
        assert [provider["id"] for provider in state["providers"]] == [
            "deepseek",
            "openrouter",
            "xai",
            "custom",
        ]
        local = next(provider for provider in state["providers"] if provider["id"] == "custom")
        assert local["name"] == "Desk GPU"
        assert local["base_url"] == "http://192.0.2.10:8090/v1"
        assert local["model"] == "example-local-model"
        assert local["configured"] is True
        assert local["api_key_required"] is False
        assert local["cold_start"] is True
        assert local["kind"] == "local"

        models = client.post("/api/providers/custom/models", json={})
        assert models.status_code == 200
        assert models.json()["source"] == "live"
        assert "deepseek-chat" in models.json()["models"]
        assert mock_provider.models_calls == 1

        tested = client.post("/api/providers/custom/test", json={})
        assert tested.status_code == 200
        assert tested.json()["ok"] is True
        assert "example-local-model" in tested.json()["message"]


# ---------------------------------------------------------------------------
# Translation, streaming, export, and history
# ---------------------------------------------------------------------------


def test_translation_job_streams_exports_and_supports_history_edits(api_client: TestClient, mock_provider: MockProvider):
    document = parse_markdown(api_client)
    assert document["format"] == "md"
    translatable_indices = [
        index for index, block in enumerate(document["blocks"])
        if block["translatable"] and block["type"] != "code"
        and (block["text"].strip() if block["type"] != "table" else any(cell.strip() for row in block["rows"] for cell in row))
    ]
    job_id = start_job(
        api_client,
        document,
        glossary=[{"source": "paragraph", "target": "paragraphe"}, {"source": "Glossaria", "do_not_translate": True}],
    )
    events = read_events(api_client, job_id)
    types = [event["type"] for event in events]
    assert types[0] == "job"
    assert "chunk_start" in types and "chunk_done" in types
    done = events[-1]
    assert done["status"] == "completed"
    assert done["translated_blocks"] == len(translatable_indices)
    assert len([event for event in events if event["type"] == "block"]) == len(translatable_indices)
    assert all(event["seq"] > 0 for event in events)

    record = api_client.get(f"/api/history/{job_id}").json()
    assert record["status"] == "completed"
    assert record["title"] == "Heading"
    assert record["error"] is None
    assert [block["status"] for block in record["output_blocks"]] == ["done"] * (len(record["output_blocks"]) - 1) + ["kept"]
    assert record["output_blocks"][0]["text"] == "FR: Heading"
    table = record["output_blocks"][4]
    assert table["rows"] == [["FR:Col A", "FR:Col B"], ["FR:alpha", "FR:beta"]]
    assert record["output_blocks"][-1]["text"] == "print('keep me')"
    assert record["settings"]["glossary"][0]["source"] == "paragraph"
    assert mock_provider.chat_calls == 1
    # No key ever reaches the client through history.
    assert SECRET not in api_client.get(f"/api/history/{job_id}").text

    # Search by source, translation, and title.
    assert api_client.get("/api/history", params={"q": "first paragraph"}).json()["total"] == 1
    assert api_client.get("/api/history", params={"q": "FR: Heading"}).json()["total"] == 1
    assert api_client.get("/api/history", params={"q": "nonexistent phrase"}).json()["total"] == 0
    # LIKE wildcards in user input are treated literally.
    assert api_client.get("/api/history", params={"q": "%"}).json()["total"] == 0

    # Export as Markdown and as DOCX.
    export_payload = {
        "format": "md",
        "document": record["document"],
        "output_blocks": record["output_blocks"],
        "title": record["title"],
        "target_language": "fr",
    }
    exported = api_client.post("/api/export", json=export_payload)
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("text/markdown")
    assert "attachment;" in exported.headers["content-disposition"]
    assert exported.headers["content-disposition"].endswith(".md\"") or ".md" in exported.headers["content-disposition"]
    text = exported.text
    assert "# FR: Heading" in text
    assert "- FR: bullet one" in text
    assert "| FR:Col A | FR:Col B |" in text
    assert "print('keep me')" in text

    export_payload["format"] = "docx"
    docx_response = api_client.post("/api/export", json=export_payload)
    assert docx_response.status_code == 200
    assert docx_response.content[:2] == b"PK"
    assert docx_response.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.wordprocessingml.document")

    # Partial exports substitute translated blocks and keep original text for the rest.
    incomplete = json.loads(json.dumps(record["output_blocks"]))
    incomplete[1]["status"] = "pending"
    incomplete[1]["text"] = ""
    export_payload["format"] = "md"
    export_payload["output_blocks"] = incomplete
    partial = api_client.post("/api/export", json=export_payload)
    assert partial.status_code == 200
    assert "# FR: Heading" in partial.text
    assert "This is the first paragraph, written in English for translation testing." in partial.text

    # PATCH persists an inline edit and an updated title.
    edited_blocks = json.loads(json.dumps(record["output_blocks"]))
    edited_blocks[1]["text"] = "FR: An edited paragraph, paragraphe."
    patched = api_client.patch(f"/api/history/{job_id}", json={"output_blocks": edited_blocks, "title": "Edited title"})
    assert patched.status_code == 200
    assert patched.json()["title"] == "Edited title"
    refreshed = api_client.get(f"/api/history/{job_id}").json()
    assert refreshed["title"] == "Edited title"
    assert refreshed["output_blocks"][1]["text"] == "FR: An edited paragraph, paragraphe."
    assert api_client.get("/api/history", params={"q": "edited paragraph"}).json()["total"] == 1

    # PATCH must reject structurally different block lists.
    bad_blocks = edited_blocks[:-1]
    assert api_client.patch(f"/api/history/{job_id}", json={"output_blocks": bad_blocks}).status_code == 400
    assert api_client.patch(f"/api/history/{job_id}", json={"title": "   "}).status_code == 400
    assert api_client.patch("/api/history/does-not-exist", json={"title": "x"}).status_code == 404

    # Delete and verify the historical record is gone.
    deleted = api_client.delete(f"/api/history/{job_id}")
    assert deleted.status_code == 200 and deleted.json()["ok"] is True
    assert api_client.get(f"/api/history/{job_id}").status_code == 404
    assert api_client.get("/api/history").json()["total"] == 0
    assert api_client.delete(f"/api/history/{job_id}").status_code == 404


def test_partial_translation_retry_block_and_final_success(api_client: TestClient, mock_provider: MockProvider):
    long_paragraph = "A deliberately long normal paragraph " + ("with many ordinary words " * 40) + "ending here."
    document = parse_markdown(
        api_client,
        f"# Heading\n\n{long_paragraph}\n\nPOISON_PILL paragraph that will fail once.\n",
    )
    poison_index = next(
        index for index, block in enumerate(document["blocks"]) if "POISON_PILL" in block.get("text", "")
    )
    # With this small chunk budget the poison paragraph is isolated in its own chunk.
    job_id = start_job(api_client, document, chunk_chars=400)
    events = read_events(api_client, job_id)
    assert events[-1]["status"] == "partial"
    failed_event = next(event for event in events if event["type"] == "block_error")
    assert poison_index in failed_event["block_indices"]
    assert "JSON" in failed_event["error"] or "json" in failed_event["error"].lower()
    record = api_client.get(f"/api/history/{job_id}").json()
    assert record["status"] == "partial"
    assert record["output_blocks"][poison_index]["status"] == "error"
    assert record["output_blocks"][poison_index]["error"]
    assert record["output_blocks"][0]["status"] == "done"
    assert api_client.get("/api/history").json()["items"][0]["status"] == "partial"
    assert api_client.get(f"/api/history/{job_id}").json()["error"]

    # Only the failed block is retried, and the upstream now returns valid JSON.
    mock_provider.fail_poison = False
    retried = api_client.post(f"/api/jobs/{job_id}/retry", json={"block_indices": [poison_index]})
    assert retried.status_code == 200
    assert retried.json()["status"] == "running"
    assert retried.json()["run_id"] == 2
    retry_events = read_events(api_client, job_id)
    assert retry_events[-1]["status"] == "completed"
    block_events = [event for event in retry_events if event["type"] == "block"]
    assert [event["block_index"] for event in block_events] == [poison_index]
    record = api_client.get(f"/api/history/{job_id}").json()
    assert record["status"] == "completed"
    assert record["output_blocks"][poison_index]["status"] == "done"
    assert record["output_blocks"][poison_index]["text"].startswith("FR: POISON_PILL")
    assert record["output_blocks"][0]["text"] == "FR: Heading"

    # Retrying when everything is done produces a clear validation error.
    nothing = api_client.post(f"/api/jobs/{job_id}/retry", json={})
    assert nothing.status_code == 400
    assert "already translated" in nothing.json()["detail"]
    invalid = api_client.post(f"/api/jobs/{job_id}/retry", json={"block_indices": [999]})
    assert invalid.status_code == 400
    assert "Invalid block index" in invalid.json()["detail"]


def test_fatal_provider_error_marks_remaining_blocks_and_stops(api_client: TestClient, mock_provider: MockProvider):
    mock_provider.fatal = True
    long_text = "This is a deliberately long paragraph " + ("with many words " * 60) + "ending here."
    document = parse_markdown(api_client, f"{long_text}\n\n{long_text}\n\n{long_text}\n")
    job_id = start_job(api_client, document, chunk_chars=400)
    events = read_events(api_client, job_id)
    done = events[-1]
    assert done["status"] == "error"
    assert "rejected the API key" in (done["error"] or "")
    # The first call was fatal, so no further chunks should reach the provider.
    assert mock_provider.chat_calls == 1
    record = api_client.get(f"/api/history/{job_id}").json()
    assert record["status"] == "error"
    assert all(block["status"] == "error" for block in record["output_blocks"])
    assert all("rejected the API key" in (block["error"] or "") for block in record["output_blocks"])
    assert SECRET not in api_client.get(f"/api/history/{job_id}").text
    # A failed job can be retried once the provider recovers.
    mock_provider.fatal = False
    retry = api_client.post(f"/api/jobs/{job_id}/retry", json={})
    assert retry.status_code == 200
    retry_events = read_events(api_client, job_id)
    assert retry_events[-1]["status"] == "completed"


def test_job_creation_validation_errors(api_client: TestClient, api_client_without_key: TestClient):
    document = parse_markdown(api_client)
    missing_key = api_client_without_key.post(
        "/api/jobs", json={"document": document, "settings": job_settings()}
    )
    assert missing_key.status_code == 400
    assert "No API key" in missing_key.json()["detail"]

    invalid_target = api_client.post(
        "/api/jobs", json={"document": document, "settings": job_settings(target_language="zz")}
    )
    assert invalid_target.status_code == 400 and "Unsupported target language" in invalid_target.json()["detail"]
    invalid_source = api_client.post(
        "/api/jobs", json={"document": document, "settings": job_settings(source_language="zz")}
    )
    assert invalid_source.status_code == 400 and "Unsupported source language" in invalid_source.json()["detail"]
    unknown_provider = api_client.post(
        "/api/jobs", json={"document": document, "settings": job_settings(provider="nope")}
    )
    assert unknown_provider.status_code == 400 and "Unknown provider" in unknown_provider.json()["detail"]
    code_only = parse_markdown(api_client, "```python\nprint('nothing to translate')\n```\n")
    no_content = api_client.post("/api/jobs", json={"document": code_only, "settings": job_settings()})
    assert no_content.status_code == 400 and "no translatable content" in no_content.json()["detail"]
    # Pydantic validation errors are returned without echoing raw input values.
    bad = api_client.post("/api/jobs", json={"document": document, "settings": {"target_language": "fr", "style": "invalid"}})
    assert bad.status_code == 422
    assert "style" in bad.text


def test_garbage_job_history_events_and_unknown_ids(api_client: TestClient):
    assert api_client.get("/api/jobs/nope").status_code == 404
    assert api_client.get("/api/jobs/nope/events").status_code == 404
    assert api_client.post("/api/jobs/nope/cancel").status_code == 404
    assert api_client.post("/api/jobs/nope/retry", json={}).status_code == 404
    assert api_client.get("/api/history/nope").status_code == 404
    assert api_client.delete("/api/history/nope").status_code == 404
    assert api_client.get("/api/history", params={"limit": 0}).status_code == 422
    assert api_client.post("/api/export", json={"format": "nope"}).status_code == 422


def test_export_endpoint_unicode_filename_and_unsupported_format(api_client: TestClient, mock_provider: MockProvider):
    document = parse_markdown(api_client)
    job_id = start_job(api_client, document)
    read_events(api_client, job_id)
    record = api_client.get(f"/api/history/{job_id}").json()
    payload = {
        "format": "md",
        "document": record["document"],
        "output_blocks": record["output_blocks"],
        "title": "Résumé — 2026",
        "target_language": "fr",
    }
    response = api_client.post("/api/export", json=payload)
    assert response.status_code == 200
    disposition = response.headers["content-disposition"]
    assert "filename*=UTF-8''" in disposition
    assert "R%C3%A9sum%C3%A9" in disposition
    payload["format"] = "not-a-format"
    unsupported = api_client.post("/api/export", json=payload)
    assert unsupported.status_code == 422
    assert "Unsupported export format" in unsupported.json()["detail"]


# ---------------------------------------------------------------------------
# Multi-document queues (batches)
# ---------------------------------------------------------------------------


def batch_files(*entries: tuple[str, bytes]) -> list[tuple[str, tuple[str, bytes, str]]]:
    return [("files", (name, content, "application/octet-stream")) for name, content in entries]


def create_batch(
    client: TestClient,
    entries: list[tuple[str, bytes]],
    **overrides,
) -> str:
    response = client.post(
        "/api/batches",
        files=batch_files(*entries),
        data={
            "settings": json.dumps(job_settings(**overrides)),
            "title": "Test queue",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "running"
    assert body["total_documents"] == len(entries)
    return body["batch_id"]


def read_batch_events(client: TestClient, batch_id: str) -> list[dict]:
    events: list[dict] = []
    with client.stream("GET", f"/api/batches/{batch_id}/events?after=0") as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if not line.startswith("data:"):
                continue
            event = json.loads(line[5:].strip())
            events.append(event)
            if event.get("type") == "done":
                break
    assert events and events[-1]["type"] == "done"
    return events


def wait_for_batch_state(client: TestClient, batch_id: str, predicate, timeout: float = 3.0) -> dict:
    import time

    deadline = time.monotonic() + timeout
    body: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/batches/{batch_id}")
        assert response.status_code == 200
        body = response.json()
        if predicate(body):
            return body
        time.sleep(0.02)
    raise AssertionError(f"batch condition not met: {body}")


def test_batch_queue_streams_in_order_persists_history_and_exports_combined(
    api_client: TestClient, mock_provider: MockProvider
):
    entries = [
        ("first.md", b"# First Title\n\nAlpha body for the first document."),
        ("second.txt", b"Beta body for the second document."),
    ]
    batch_id = create_batch(api_client, entries)
    events = read_batch_events(api_client, batch_id)
    types = [event["type"] for event in events]
    assert types[0] == "batch"
    assert "item" in types
    done = events[-1]
    assert done["status"] == "completed"
    assert done["summary"]["completed_documents"] == 2
    assert [item["state"] for item in done["summary"]["documents"]] == [
        "completed",
        "completed",
    ]
    assert [item["index"] for item in done["summary"]["documents"]] == [0, 1]
    assert [item["position"] for item in done["summary"]["documents"]] == [1, 2]
    # The first document finished before the second one started translating.
    item_events = [event for event in events if event["type"] == "item"]
    first_completed_at = next(
        index
        for index, event in enumerate(item_events)
        if event["item"]["index"] == 0 and event["item"]["state"] == "completed"
    )
    second_parsing_at = next(
        index
        for index, event in enumerate(item_events)
        if event["item"]["index"] == 1 and event["item"]["state"] == "parsing"
    )
    assert first_completed_at < second_parsing_at

    batch = api_client.get(f"/api/batches/{batch_id}").json()
    assert batch["status"] == "completed"
    assert batch["total_documents"] == 2
    assert batch["completed_documents"] == 2
    assert batch["failed_documents"] == 0
    documents = batch["documents"]
    first_history = api_client.get(f"/api/history/{documents[0]['history_id']}").json()
    second_history = api_client.get(f"/api/history/{documents[1]['history_id']}").json()
    assert first_history["batch_id"] == batch_id and first_history["batch_index"] == 0
    assert second_history["batch_id"] == batch_id and second_history["batch_index"] == 1
    assert first_history["status"] == "completed"
    assert second_history["status"] == "completed"
    assert first_history["output_blocks"][0]["text"] == "FR: First Title"

    # Individual document export still works through its history id.
    individual = api_client.post(
        "/api/export",
        json={"format": "md", "job_id": documents[0]["history_id"]},
    )
    assert individual.status_code == 200
    assert "FR: First Title" in individual.text
    assert "Beta body" not in individual.text

    # Combined export includes every completed document in queue order.
    combined = api_client.post(
        "/api/export", json={"format": "md", "batch_id": batch_id}
    )
    assert combined.status_code == 200
    assert combined.headers["content-type"].startswith("text/markdown")
    text = combined.text
    assert "FR: First Title" in text
    assert "FR: Beta body for the second document." in text
    assert text.index("FR: First Title") < text.index("FR: Beta body")
    combined_docx = api_client.post(
        "/api/export", json={"format": "docx", "batch_id": batch_id}
    )
    assert combined_docx.status_code == 200
    assert combined_docx.content[:2] == b"PK"


def test_batch_partial_failure_continues_and_retry_completes_failed_document(
    api_client: TestClient, mock_provider: MockProvider
):
    long_good = ("Opening paragraph " + ("ordinary words " * 60)).encode()
    long_bad = ("POISON_PILL paragraph " + ("ordinary words " * 60)).encode()
    long_good_two = ("Closing paragraph " + ("ordinary words " * 60)).encode()
    batch_id = create_batch(
        api_client,
        [("a.md", long_good), ("b.md", long_bad), ("c.md", long_good_two)],
        chunk_chars=400,
    )
    events = read_batch_events(api_client, batch_id)
    done = events[-1]
    assert done["status"] == "partial"
    summary = done["summary"]
    assert summary["completed_documents"] == 2
    assert summary["failed_documents"] == 1
    failed = next(item for item in summary["documents"] if item["state"] == "failed")
    assert failed["error"]
    assert failed["index"] == 1
    batch = api_client.get(f"/api/batches/{batch_id}").json()
    assert batch["status"] == "partial"
    failed_history = api_client.get(f"/api/history/{failed['history_id']}").json()
    assert failed_history["status"] == "partial"
    assert failed_history["batch_id"] == batch_id

    # Retry only the failed document once the provider behaves again.
    mock_provider.fail_poison = False
    retried = api_client.post(f"/api/batches/{batch_id}/retry", json={})
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "running"
    assert retried.json()["run_id"] == 2
    retry_events = read_batch_events(api_client, batch_id)
    assert retry_events[-1]["status"] == "completed"
    batch = api_client.get(f"/api/batches/{batch_id}").json()
    assert batch["status"] == "completed"
    assert batch["completed_documents"] == 3
    assert [item["state"] for item in batch["documents"]] == [
        "completed",
        "completed",
        "completed",
    ]
    retried_history = api_client.get(f"/api/history/{failed['history_id']}").json()
    assert retried_history["status"] == "completed"
    assert retried_history["batch_id"] == batch_id
    # A retry with nothing failed is a clear validation error.
    nothing = api_client.post(f"/api/batches/{batch_id}/retry", json={})
    assert nothing.status_code == 400
    assert "no failed documents" in nothing.json()["detail"]


def test_batch_parse_failure_continues_and_reports_error(
    api_client: TestClient, mock_provider: MockProvider
):
    batch_id = create_batch(
        api_client,
        [
            ("broken.pdf", b"this is not a real pdf"),
            ("good.md", b"# Good\n\nStill translated after a broken neighbour."),
        ],
    )
    events = read_batch_events(api_client, batch_id)
    done = events[-1]
    assert done["status"] == "partial"
    documents = done["summary"]["documents"]
    assert documents[0]["state"] == "failed"
    assert "PDF" in (documents[0]["error"] or "")
    assert documents[0]["history_id"] is None
    assert documents[1]["state"] == "completed"
    batch = api_client.get(f"/api/batches/{batch_id}").json()
    assert batch["failed_documents"] == 1
    # The combined export keeps the successfully processed document.
    combined = api_client.post("/api/export", json={"format": "md", "batch_id": batch_id})
    assert combined.status_code == 200
    assert "FR: Good" in combined.text

    # Retrying the broken document fails again without breaking the queue.
    retried = api_client.post(f"/api/batches/{batch_id}/retry", json={})
    assert retried.status_code == 200
    retry_events = read_batch_events(api_client, batch_id)
    assert retry_events[-1]["status"] == "partial"
    still_failed = next(
        item for item in retry_events[-1]["summary"]["documents"] if item["index"] == 0
    )
    assert still_failed["state"] == "failed"


def test_batch_cancel_item_and_queue_endpoints(api_client: TestClient, monkeypatch):
    import asyncio
    import time

    slow = {"on": True}

    async def fake_chat(effective, messages, **kwargs):
        if slow["on"]:
            await asyncio.sleep(2.0)
        user = json.loads(messages[-1]["content"])
        translations = []
        for unit in user["units"]:
            if "rows" in unit:
                translations.append(
                    {
                        "id": unit["id"],
                        "rows": [["FR:" + cell if cell else "" for cell in row] for row in unit["rows"]],
                    }
                )
            else:
                translations.append({"id": unit["id"], "text": "FR: " + unit["text"]})
        return json.dumps({"translations": translations})

    monkeypatch.setattr("app.translators.engine.chat_completion", fake_chat)
    batch_id = create_batch(
        api_client,
        [
            ("a.md", b"Alpha paragraph."),
            ("b.md", b"Beta paragraph."),
            ("c.md", b"Gamma paragraph."),
        ],
    )
    batch = wait_for_batch_state(
        api_client,
        batch_id,
        lambda body: body["documents"][0]["state"] == "translating",
    )
    first_item = batch["documents"][0]["item_id"]
    third_item = batch["documents"][2]["item_id"]

    # Cancel a queued document on its own.
    cancelled_third = api_client.post(
        f"/api/batches/{batch_id}/documents/{third_item}/cancel"
    )
    assert cancelled_third.status_code == 200
    body = cancelled_third.json()
    assert body["documents"][2]["state"] == "cancelled"
    assert body["documents"][0]["state"] == "translating"

    # Cancel the active document; the queue continues with the next one.
    cancelled_first = api_client.post(
        f"/api/batches/{batch_id}/documents/{first_item}/cancel"
    )
    assert cancelled_first.status_code == 200
    cancelled = wait_for_batch_state(
        api_client,
        batch_id,
        lambda summary: summary["documents"][0]["state"] == "cancelled"
        and summary["documents"][1]["state"] == "translating",
    )
    assert cancelled["documents"][0]["state"] == "cancelled"

    # Cancel the rest of the queue.
    rest = api_client.post(f"/api/batches/{batch_id}/cancel")
    assert rest.status_code == 200
    body = rest.json()
    assert body["status"] == "cancelled"
    assert all(item["state"] == "cancelled" for item in body["documents"])

    # Retry all cancelled documents with a responsive provider.
    slow["on"] = False
    retried = api_client.post(f"/api/batches/{batch_id}/retry", json={})
    assert retried.status_code == 200
    events = read_batch_events(api_client, batch_id)
    assert events[-1]["status"] == "completed"
    final = api_client.get(f"/api/batches/{batch_id}").json()
    assert final["completed_documents"] == 3

    # Unknown ids and cancelling a completed document return clear errors.
    assert api_client.get("/api/batches/nope").status_code == 404
    assert api_client.get("/api/batches/nope/events").status_code == 404
    assert api_client.post("/api/batches/nope/cancel").status_code == 404
    assert api_client.post(f"/api/batches/{batch_id}/retry", json={}).status_code == 400
    assert (
        api_client.post(
            f"/api/batches/{batch_id}/documents/{first_item}/cancel"
        ).status_code
        == 409
    )
    assert (
        api_client.post(
            f"/api/batches/{batch_id}/documents/does-not-exist/cancel"
        ).status_code
        == 404
    )


def test_failed_queue_source_remains_available_after_staging_cleanup(api_client: TestClient):
    import os
    import time

    batch_id = create_batch(api_client, [("broken.pdf", b"invalid PDF")])
    assert read_batch_events(api_client, batch_id)[-1]["status"] == "error"
    state = api_client.app.state
    item = state.history.get_batch(batch_id)["documents"][0]
    source_id = item["source_id"]
    path = state.sources.staged_dir / source_id
    old = time.time() - 172800
    os.utime(path, (old, old))
    unrelated = state.sources.stage(b"unclaimed upload")
    os.utime(state.sources.staged_dir / unrelated, (old, old))
    state.sources.cleanup_staging(retained=state.history.retained_batch_sources())
    assert path.is_file()
    assert not (state.sources.staged_dir / unrelated).exists()


def test_job_events_can_restore_terminal_snapshot_from_history(api_client: TestClient):
    document = parse_markdown(api_client, "# Saved title\n\nA paragraph.")
    job = api_client.post("/api/jobs", json={"document": document, "settings": job_settings()}).json()
    job_id = job["job_id"]
    assert read_events(api_client, job_id)[-1]["status"] == "completed"
    api_client.app.state.manager.jobs.pop(job_id)
    response = api_client.get(f"/api/jobs/{job_id}/events?after=100")
    assert response.status_code == 200
    event = json.loads(response.text.split("data: ", 1)[1])
    assert event["status"] == "completed"
    assert len(event["block_updates"]) == len(document["blocks"])


def test_restart_reconciles_queue_when_last_chunk_was_already_saved(api_client: TestClient):
    batch_id = create_batch(api_client, [("complete.md", b"# Complete\n\nDone.")])
    done = read_batch_events(api_client, batch_id)[-1]
    job_id = done["summary"]["documents"][0]["history_id"]
    state = api_client.app.state
    history = state.history
    # Simulate the crash window after a final chunk was committed but before
    # terminal job and queue statuses reached their respective records.
    history.update(job_id, status="running")
    documents = history.get_batch(batch_id)["documents"]
    documents[0]["state"] = "translating"
    history.update_batch(batch_id, status="running", documents=documents)
    history.mark_interrupted()
    history.mark_interrupted_batches()
    assert history.get(job_id)["status"] == "completed"
    queue = history.get_batch(batch_id)
    assert queue["status"] == "completed"
    assert queue["documents"][0]["state"] == "completed"


def test_async_parse_job_reports_progress_and_returns_document(api_client):
    import time

    resp = api_client.post(
        "/api/parse/jobs",
        files={"file": ("notes.txt", b"Hello async parse job.\n\nSecond paragraph.", "text/plain")},
    )
    assert resp.status_code == 200
    created = resp.json()
    job_id = created["job_id"]
    assert created["status"] in {"running", "done"}

    # Poll until done
    snapshot = created
    for _ in range(50):
        poll = api_client.get(f"/api/parse/jobs/{job_id}")
        assert poll.status_code == 200
        snapshot = poll.json()
        if snapshot["status"] != "running":
            break
        time.sleep(0.02)

    assert snapshot["status"] == "done"
    assert snapshot["percent"] == 100
    assert snapshot["document"]["filename"] == "notes.txt"
    assert snapshot["document"]["metadata"]["word_count"] >= 5

    # SSE endpoint replays terminal snapshot cleanly
    with api_client.stream("GET", f"/api/parse/jobs/{job_id}/events") as stream:
        assert stream.status_code == 200
        assert stream.headers.get("x-accel-buffering") == "no"
        body = "".join(stream.iter_text())
    assert '"status": "done"' in body

    # Unknown job returns 404
    assert api_client.get("/api/parse/jobs/nonexistent-job").status_code == 404
