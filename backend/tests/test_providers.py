"""Provider configuration, key masking, security, and HTTP client tests."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import stat
from pathlib import Path

import httpx
import pytest

from app.translators import providers as provider_module
from app.translators.providers import (
    PRESETS,
    EffectiveProvider,
    ProviderAuthError,
    ProviderConfigError,
    ProviderError,
    ProviderStore,
    chat_completion,
    fetch_models,
    mask_key,
    test_connection as probe_connection,
)

SECRET = "fake-key-00000000"
SECRET_TAIL = "0000"


def make_store(tmp_path: Path, env: dict[str, str] | None = None) -> ProviderStore:
    return ProviderStore(tmp_path / "config.json", env=dict(env or {}))


def effective_deepseek(api_key: str | None = SECRET, model: str = "deepseek-chat") -> EffectiveProvider:
    preset = PRESETS["deepseek"]
    return EffectiveProvider(
        preset=preset,
        base_url=preset.base_url,
        model=model,
        api_key=api_key,
        key_source="config" if api_key else None,
        stored_key=bool(api_key),
    )


def effective_local(
    api_key: str | None = None,
    model: str = "example-local-model",
    base_url: str = "http://192.0.2.10:8090/v1",
    env: dict[str, str] | None = None,
) -> EffectiveProvider:
    preset = PRESETS["custom"]
    return EffectiveProvider(
        preset=preset,
        base_url=base_url,
        model=model,
        api_key=api_key,
        key_source="config" if api_key else None,
        stored_key=bool(api_key),
        env=env,
    )


# ---------------------------------------------------------------------------
# Masking and persistence
# ---------------------------------------------------------------------------


def test_mask_key_never_reveals_the_full_secret():
    assert mask_key(None) is None
    assert mask_key("") is None
    masked = mask_key(SECRET)
    assert masked == "••••••••" + SECRET_TAIL
    assert SECRET not in masked
    assert mask_key("short-key") == "••••••••"  # short keys reveal no characters at all


def test_default_provider_state_exposes_only_masked_information(tmp_path: Path):
    store = make_store(tmp_path, env={})
    state = store.public_state()
    assert state["active_provider"] == "deepseek"
    assert [provider["id"] for provider in state["providers"]] == [
        "deepseek",
        "openrouter",
        "xai",
        "custom",
    ]
    by_id = {provider["id"]: provider for provider in state["providers"]}
    assert by_id["deepseek"]["has_api_key"] is False
    assert by_id["deepseek"]["configured"] is False
    assert by_id["deepseek"]["api_key_masked"] is None
    assert by_id["deepseek"]["key_env_var"] is None
    assert by_id["deepseek"]["base_url"] == "https://api.deepseek.com/v1"
    assert by_id["openrouter"]["base_url"] == "https://openrouter.ai/api/v1"
    assert by_id["xai"]["base_url"] == "https://api.x.ai/v1"
    assert by_id["custom"]["base_url"] == "http://localhost:11434/v1"
    assert by_id["custom"]["base_url_editable"] is True
    assert by_id["custom"]["api_key_required"] is False
    assert by_id["custom"]["cold_start"] is True
    assert by_id["custom"]["kind"] == "local"
    assert by_id["deepseek"]["kind"] == "cloud"
    assert by_id["custom"]["configured"] is True
    # Nothing secret can appear in the public representation.
    assert SECRET not in json.dumps(state)


def test_saving_a_key_writes_a_0600_file_and_returns_only_a_mask(tmp_path: Path):
    config_path = tmp_path / "config.json"
    store = ProviderStore(config_path, env={})
    info = store.update("deepseek", api_key=SECRET, model="deepseek-reasoner")

    assert info["has_api_key"] is True
    assert info["api_key_masked"] == "••••••••" + SECRET_TAIL
    assert info["key_origin"] == "config"
    assert info["key_env_var"] is None
    assert info["configured"] is True
    assert info["model"] == "deepseek-reasoner"
    assert SECRET not in json.dumps(info)
    assert SECRET not in json.dumps(store.public_state())

    raw = json.loads(config_path.read_text(encoding="utf-8"))
    assert raw["providers"]["deepseek"]["api_key"] == SECRET
    assert raw["providers"]["deepseek"]["model"] == "deepseek-reasoner"
    if os.name != "nt":
        assert stat.S_IMODE(config_path.stat().st_mode) == 0o600

    effective = store.get_effective("deepseek")
    assert effective.api_key == SECRET
    assert effective.model == "deepseek-reasoner"
    assert effective.key_source == "config"


def test_key_masking_returns_no_raw_key_in_any_provider_state(tmp_path: Path):
    store = make_store(tmp_path, env={})
    for provider_id in ("deepseek", "openrouter", "xai"):
        store.update(provider_id, api_key=f"{SECRET}-{provider_id}")
    state_text = json.dumps(store.public_state(), ensure_ascii=False)
    for provider_id in ("deepseek", "openrouter", "xai"):
        assert f"{SECRET}-{provider_id}" not in state_text
    assert "••••••••" in state_text


def test_environment_keys_are_used_when_no_saved_key_exists(tmp_path: Path):
    store = make_store(
        tmp_path,
        env={
            "DEEPSEEK_API_KEY": "fake-key-00000001",
            "OPENROUTER_API_KEY": "fake-key-00000002",
        },
    )
    by_id = {provider["id"]: provider for provider in store.public_state()["providers"]}
    assert by_id["deepseek"]["has_api_key"] is True
    assert by_id["deepseek"]["key_origin"] == "environment"
    assert by_id["deepseek"]["key_env_var"] == "DEEPSEEK_API_KEY"
    assert by_id["deepseek"]["api_key_masked"] == "••••••••0001"
    assert by_id["deepseek"]["configured"] is True
    assert by_id["openrouter"]["key_origin"] == "environment"
    assert by_id["openrouter"]["key_env_var"] == "OPENROUTER_API_KEY"
    assert by_id["xai"]["has_api_key"] is False
    assert store.get_effective("deepseek").api_key == "fake-key-00000001"
    assert store.get_effective("openrouter").api_key == "fake-key-00000002"
    # Environment secrets must not leak through the public state.
    text = json.dumps(store.public_state())
    assert "fake-key-00000001" not in text
    assert "fake-key-00000002" not in text


def test_config_key_overrides_env_and_clear_falls_back_to_env(tmp_path: Path):
    store = make_store(tmp_path, env={"DEEPSEEK_API_KEY": "fake-key-00000003"})
    store.update("deepseek", api_key=SECRET)
    effective = store.get_effective("deepseek")
    assert effective.api_key == SECRET and effective.key_source == "config"

    info = store.update("deepseek", clear_api_key=True)
    assert info["has_api_key"] is True
    assert info["key_origin"] == "environment"
    assert info["api_key_masked"] == "••••••••0003"
    assert store.get_effective("deepseek").api_key == "fake-key-00000003"
    assert SECRET not in store.path.read_text(encoding="utf-8")

    store2 = make_store(tmp_path / "other", env={})
    store2.update("deepseek", api_key=SECRET)
    info2 = store2.update("deepseek", clear_api_key=True)
    assert info2["has_api_key"] is False
    assert info2["configured"] is False


def test_local_provider_uses_cold_start_environment_defaults(tmp_path: Path):
    store = make_store(
        tmp_path,
        env={
            "GLOSSARIA_STRATA_URL": "http://192.0.2.10:8090",
            "GLOSSARIA_STRATA_MODEL": "example-local-model",
            "GLOSSARIA_STRATA_LABEL": "Desk GPU",
        },
    )
    by_id = {provider["id"]: provider for provider in store.public_state()["providers"]}
    local = by_id["custom"]

    assert "strata" not in by_id
    assert PRESETS["custom"].id == "custom"
    assert local["name"] == "Desk GPU"
    assert local["base_url"] == "http://192.0.2.10:8090/v1"
    assert local["default_base_url"] == "http://192.0.2.10:8090/v1"
    assert local["model"] == "example-local-model"
    assert local["default_model"] == "example-local-model"
    assert "example-local-model" in local["default_models"]
    assert local["api_key_required"] is False
    assert local["base_url_editable"] is True
    assert local["cold_start"] is True
    assert local["kind"] == "local"
    assert local["configured"] is True

    effective = store.get_effective("custom")
    assert effective.base_url == "http://192.0.2.10:8090/v1"
    assert effective.model == "example-local-model"
    assert effective.preset.id == "custom"


def test_legacy_strata_config_is_migrated_into_custom(tmp_path: Path):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "version": 1,
                "active_provider": "strata",
                "providers": {
                    "strata": {
                        "base_url": "http://192.0.2.10:8090",
                        "model": "example-local-model",
                    }
                },
                "onboarding_completed": True,
            }
        ),
        encoding="utf-8",
    )
    store = make_store(tmp_path, env={})
    state = store.public_state()
    by_id = {provider["id"]: provider for provider in state["providers"]}

    assert state["active_provider"] == "custom"
    assert list(by_id) == ["deepseek", "openrouter", "xai", "custom"]
    assert by_id["custom"]["active"] is True
    assert by_id["custom"]["base_url"] == "http://192.0.2.10:8090/v1"
    assert by_id["custom"]["model"] == "example-local-model"
    effective = store.active_for_request("custom", None)
    assert effective.base_url == "http://192.0.2.10:8090/v1"
    assert effective.model == "example-local-model"


def test_legacy_strata_entry_does_not_override_an_active_custom_provider(tmp_path: Path):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "version": 1,
                "active_provider": "custom",
                "providers": {
                    "custom": {
                        "base_url": "http://localhost:11434",
                        "model": "qwen2.5",
                    },
                    "strata": {
                        "base_url": "http://192.0.2.10:8090",
                        "model": "example-local-model",
                    },
                },
                "onboarding_completed": True,
            }
        ),
        encoding="utf-8",
    )
    store = make_store(tmp_path, env={})
    state = store.public_state()
    by_id = {provider["id"]: provider for provider in state["providers"]}

    assert state["active_provider"] == "custom"
    assert list(by_id) == ["deepseek", "openrouter", "xai", "custom"]
    assert by_id["custom"]["base_url"] == "http://localhost:11434/v1"
    assert by_id["custom"]["model"] == "qwen2.5"


def test_local_env_api_key_is_optional_and_masked(tmp_path: Path):
    store = make_store(
        tmp_path,
        env={
            "GLOSSARIA_STRATA_URL": "http://192.0.2.10:8090/v1",
            "GLOSSARIA_STRATA_MODEL": "example-local-model",
            "GLOSSARIA_STRATA_API_KEY": "fake-key-00000004",
        },
    )
    local = {provider["id"]: provider for provider in store.public_state()["providers"]}["custom"]
    assert local["has_api_key"] is True
    assert local["key_origin"] == "environment"
    assert local["key_env_var"] == "GLOSSARIA_STRATA_API_KEY"
    assert local["api_key_masked"] == "••••••••0004"
    assert "fake-key-00000004" not in json.dumps(store.public_state())
    assert store.get_effective("custom").api_key == "fake-key-00000004"


def test_settings_persist_across_store_instances(tmp_path: Path):
    store = make_store(tmp_path, env={})
    store.update("custom", base_url="http://127.0.0.1:11434", model="qwen2.5")
    store.activate("custom")
    assert store.public_state()["active_provider"] == "custom"

    reloaded = make_store(tmp_path, env={})
    assert reloaded.active_provider_id() == "custom"
    custom = reloaded.get_effective("custom")
    assert custom.base_url == "http://127.0.0.1:11434/v1"  # /v1 is appended for a bare custom URL
    assert custom.model == "qwen2.5"


def test_onboarding_flag_defaults_false_and_persists(tmp_path: Path):
    store = make_store(tmp_path, env={})
    assert store.is_onboarding_complete() is False
    assert store.public_state()["onboarding_completed"] is False

    store.update("deepseek", api_key=SECRET, model="deepseek-chat")
    assert store.set_onboarding_complete(True) is True
    assert store.is_onboarding_complete() is True
    assert store.public_state()["onboarding_completed"] is True

    # A provider update must not wipe the completed-setup flag.
    store.update("deepseek", model="deepseek-reasoner")
    reloaded = make_store(tmp_path, env={})
    assert reloaded.is_onboarding_complete() is True
    assert reloaded.public_state()["onboarding_completed"] is True
    raw = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert raw["onboarding_completed"] is True
    # The public/API-visible state still never exposes the raw key.
    assert SECRET not in json.dumps(reloaded.public_state())

    assert reloaded.set_onboarding_complete(False) is False
    assert make_store(tmp_path, env={}).is_onboarding_complete() is False


def test_updating_environment_source_requires_override_but_public_state_stays_masked(tmp_path):
    store = make_store(tmp_path, env={"XAI_API_KEY": "fake-key-00000005"})
    info = store.public_state()["providers"][2]
    assert info["key_origin"] == "environment"
    override = store.update("xai", api_key="fake-key-00000006")
    assert override["key_origin"] == "config"
    assert override["api_key_masked"].endswith("0006")


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def test_unknown_provider_and_invalid_settings_are_rejected(tmp_path: Path):
    store = make_store(tmp_path, env={})
    with pytest.raises(ProviderConfigError, match="Unknown provider"):
        store.update("not-a-provider", model="x")
    with pytest.raises(ProviderConfigError, match="Unknown provider"):
        store.activate("not-a-provider")
    with pytest.raises(ProviderConfigError, match="Model ID cannot be empty"):
        store.update("deepseek", model="   ")
    with pytest.raises(ProviderConfigError, match="fixed base URL"):
        store.update("deepseek", base_url="https://evil.example/v1")
    # Re-submitting the fixed URL with a trailing slash is harmless.
    info = store.update("deepseek", base_url="https://api.deepseek.com/v1/")
    assert info["base_url"] == "https://api.deepseek.com/v1"
    with pytest.raises(ProviderConfigError, match="http"):
        store.update("custom", base_url="ftp://localhost:11434")
    with pytest.raises(ProviderConfigError, match="credentials"):
        store.update("custom", base_url="http://user:pass@localhost:11434")
    with pytest.raises(ProviderConfigError, match="whitespace"):
        store.update("deepseek", api_key="fake key")
    with pytest.raises(ProviderConfigError, match="line breaks"):
        store.update("deepseek", model="bad\nmodel")


def test_active_for_request_requires_a_key_only_for_required_providers(tmp_path: Path):
    store = make_store(tmp_path, env={})
    with pytest.raises(ProviderConfigError, match="No API key"):
        store.active_for_request("deepseek", None)
    custom = store.active_for_request("custom", None)
    assert custom.preset.id == "custom"
    assert custom.model == PRESETS["custom"].default_model
    store.update("deepseek", api_key=SECRET)
    selected = store.active_for_request("deepseek", "deepseek-reasoner")
    assert selected.model == "deepseek-reasoner"
    assert selected.api_key == SECRET


def test_build_effective_uses_draft_values_without_persisting_them(tmp_path: Path):
    store = make_store(tmp_path, env={})
    store.update("custom", base_url="http://localhost:11434/v1", model="saved-model")
    effective = store.build_effective(
        "custom",
        base_url="http://127.0.0.1:9999",
        model="draft-model",
        api_key="fake-key-00000007",
    )
    assert effective.base_url == "http://127.0.0.1:9999/v1"
    assert effective.model == "draft-model"
    assert effective.api_key == "fake-key-00000007"
    assert effective.key_source == "draft"
    stored = store.get_effective("custom")
    assert stored.base_url == "http://localhost:11434/v1"
    assert stored.model == "saved-model"
    assert stored.api_key is None
    assert "fake-key-00000007" not in store.path.read_text(encoding="utf-8")
    assert "draft-model" not in store.path.read_text(encoding="utf-8")


def test_corrupt_config_is_reported_and_preserved_for_recovery(tmp_path: Path):
    config_path = tmp_path / "config.json"
    config_path.write_text("{not valid json", encoding="utf-8")
    store = ProviderStore(config_path, env={})
    state = store.public_state()
    assert "could not be read" in (state["config_warning"] or "")
    assert state["active_provider"] == "deepseek"
    store.update("deepseek", model="deepseek-chat")
    backup = config_path.with_name("config.json.corrupt")
    assert backup.exists()
    assert backup.read_text(encoding="utf-8") == "{not valid json"
    assert json.loads(config_path.read_text(encoding="utf-8"))["providers"]["deepseek"]["model"] == "deepseek-chat"


# ---------------------------------------------------------------------------
# HTTP client with a mocked transport
# ---------------------------------------------------------------------------


def _install_transport(monkeypatch, handler):
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(provider_module, "_transport_override", transport)
    return transport


def test_chat_completion_sends_openai_compatible_request(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"role": "assistant", "content": "Bonjour"}}], "finish_reason": "stop"},
        )

    _install_transport(monkeypatch, handler)
    effective = effective_deepseek()
    result = asyncio.run(
        chat_completion(
            effective,
            [{"role": "system", "content": "Translate."}, {"role": "user", "content": "Hello"}],
            max_tokens=64,
        )
    )
    assert result == "Bonjour"
    assert len(seen) == 1
    request = seen[0]
    assert str(request.url) == "https://api.deepseek.com/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {SECRET}"
    body = json.loads(request.content)
    assert body["model"] == "deepseek-chat"
    assert body["messages"][1]["content"] == "Hello"
    assert body["max_tokens"] == 64
    assert body["stream"] is False


def test_chat_completion_uses_env_key_when_configured(tmp_path: Path, monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]},
        )

    _install_transport(monkeypatch, handler)
    store = ProviderStore(tmp_path / "config.json", env={"DEEPSEEK_API_KEY": "fake-key-00000008"})
    effective = store.active_for_request("deepseek", None)
    assert asyncio.run(chat_completion(effective, [{"role": "user", "content": "hi"}])) == "ok"
    assert seen[0].headers["authorization"] == "Bearer fake-key-00000008"


def test_auth_errors_do_not_echo_the_api_key(monkeypatch, caplog):
    def handler(request: httpx.Request) -> httpx.Response:
        # A hostile or verbose upstream might echo the Authorization header in its error body.
        return httpx.Response(401, json={"error": {"message": f"invalid key: {request.headers.get('authorization')}"}})

    _install_transport(monkeypatch, handler)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ProviderAuthError) as excinfo:
            asyncio.run(chat_completion(effective_deepseek(), [{"role": "user", "content": "hi"}]))
        result = asyncio.run(probe_connection(effective_deepseek()))
    message = str(excinfo.value)
    assert "rejected the API key" in message
    assert SECRET not in message
    assert "Bearer" not in message
    assert result["ok"] is False
    assert SECRET not in json.dumps(result)
    assert SECRET not in caplog.text


def test_provider_error_messages_redact_the_secret(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": f"unsupported parameter for key {SECRET}"}})

    _install_transport(monkeypatch, handler)
    with pytest.raises(ProviderError) as excinfo:
        asyncio.run(chat_completion(effective_deepseek(), [{"role": "user", "content": "hi"}]))
    message = str(excinfo.value)
    assert SECRET not in message
    assert "[redacted]" in message


def test_test_connection_checks_models_and_chat(monkeypatch):
    seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if request.method == "GET" and request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]},
        )

    _install_transport(monkeypatch, handler)
    result = asyncio.run(probe_connection(effective_deepseek()))
    assert result["ok"] is True
    assert result["models_count"] == 2
    assert "deepseek-chat" in result["message"]
    assert [path.rsplit("/", 1)[-1] for _method, path in seen] == ["models", "completions"]
    assert SECRET not in json.dumps(result)


def test_test_connection_without_a_required_key_makes_no_request(monkeypatch):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - should not run
        calls.append(request)
        return httpx.Response(500)

    _install_transport(monkeypatch, handler)
    result = asyncio.run(probe_connection(effective_deepseek(api_key=None)))
    assert result["ok"] is False
    assert "No API key" in result["message"]
    assert calls == []


def test_fetch_models_parses_ollama_style_and_deduplicates(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert str(request.url) == "http://localhost:11434/v1/models"
        return httpx.Response(
            200,
            json={"models": [{"name": "llama3.2"}, {"name": "llama3.2"}, {"name": "qwen2.5"}]},
        )

    _install_transport(monkeypatch, handler)
    preset = PRESETS["custom"]
    effective = EffectiveProvider(preset, "http://localhost:11434/v1", "llama3.2", None, None, False)
    models = asyncio.run(fetch_models(effective))
    assert models == ["llama3.2", "qwen2.5"]


def test_custom_local_endpoint_works_without_an_api_key(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "llama3.2"}]})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "Hola"}, "finish_reason": "stop"}]},
        )

    _install_transport(monkeypatch, handler)
    preset = PRESETS["custom"]
    effective = EffectiveProvider(preset, "http://localhost:11434/v1", "llama3.2", None, None, False)
    result = asyncio.run(probe_connection(effective))
    assert result["ok"] is True
    assert all("authorization" not in request.headers for request in seen)


def test_local_provider_sends_an_optional_bearer_key_only_when_configured(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "example-local-model"}]})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": "OK"}, "finish_reason": "stop"}]},
    )

    _install_transport(monkeypatch, handler)
    keyless = effective_local()
    assert asyncio.run(fetch_models(keyless)) == ["example-local-model"]
    assert asyncio.run(chat_completion(keyless, [{"role": "user", "content": "hi"}])) == "OK"
    assert all("authorization" not in request.headers for request in seen)

    seen.clear()
    keyed = effective_local(api_key=SECRET)
    assert asyncio.run(fetch_models(keyed)) == ["example-local-model"]
    assert asyncio.run(chat_completion(keyed, [{"role": "user", "content": "hi"}])) == "OK"
    assert all(request.headers["authorization"] == f"Bearer {SECRET}" for request in seen)
    assert all(request.url.host == "192.0.2.10" for request in seen)


def test_local_cold_start_timeouts_apply_to_the_local_provider(monkeypatch):
    monkeypatch.delenv("GLOSSARIA_STRATA_TIMEOUT", raising=False)
    local_timeout = provider_module._provider_timeout(PRESETS["custom"], 20.0)
    assert local_timeout.connect == 20.0
    assert local_timeout.read == 600.0

    deepseek_timeout = provider_module._provider_timeout(PRESETS["deepseek"], 45.0)
    assert deepseek_timeout.connect == 15.0
    assert deepseek_timeout.read == 45.0

    monkeypatch.setenv("GLOSSARIA_STRATA_TIMEOUT", "900")
    overridden = provider_module._provider_timeout(PRESETS["custom"], 20.0)
    assert overridden.read == 900.0
    assert overridden.connect == 20.0

    # A per-store env mapping can override the process environment too.
    from_store = provider_module._provider_timeout(
        PRESETS["custom"], 20.0, {"GLOSSARIA_STRATA_TIMEOUT": "720"}
    )
    assert from_store.read == 720.0


def test_local_cold_start_errors_are_friendly(monkeypatch):
    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused", request=request)

    _install_transport(monkeypatch, refused)
    with pytest.raises(ProviderError) as excinfo:
        asyncio.run(fetch_models(effective_local()))
    assert str(excinfo.value) == (
        "Custom / Local is unreachable or still starting; check that the host is awake."
    )
    result = asyncio.run(probe_connection(effective_local()))
    assert result["ok"] is False
    assert result["message"] == (
        "Custom / Local is unreachable or still starting; check that the host is awake."
    )

    async def slow(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.2)
        return httpx.Response(200, json={"data": [{"id": "example-local-model"}]})

    _install_transport(monkeypatch, slow)
    slow_env = {"GLOSSARIA_STRATA_TIMEOUT": "0.05"}
    with pytest.raises(ProviderError) as timeout_info:
        asyncio.run(fetch_models(effective_local(env=slow_env)))
    timeout_message = str(timeout_info.value)
    assert "Custom / Local did not respond in time" in timeout_message
    assert "starting" in timeout_message
    timeout_result = asyncio.run(probe_connection(effective_local(env=slow_env)))
    assert timeout_result["ok"] is False
    assert timeout_result["message"] == (
        "Custom / Local did not respond in time. It may still be starting; "
        "check that the host is awake and try again."
    )


def test_test_connection_reports_a_missing_model_as_failed(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": [{"id": "deepseek-chat"}]})
        return httpx.Response(404, json={"error": {"message": "model not found"}})

    _install_transport(monkeypatch, handler)
    result = asyncio.run(probe_connection(effective_deepseek(model="missing-model")))
    assert result["ok"] is False
    assert "404" in result["message"]
    assert SECRET not in json.dumps(result)


def test_provider_context_limit_can_be_recovered_by_the_translation_engine(monkeypatch):
    from app.translators.providers import ProviderCapacityError
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(400, json={"error": {"message": "maximum context length exceeded"}})

    _install_transport(monkeypatch, handler)
    with pytest.raises(ProviderCapacityError):
        asyncio.run(chat_completion(effective_deepseek(), [{"role": "user", "content": "hi"}]))
    assert len(calls) == 1


def test_transient_http_timeout_and_backpressure_are_retried(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(408, headers={"Retry-After": "0"})
        if len(calls) == 2:
            return httpx.Response(503, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "Bonjour"}, "finish_reason": "stop"}]})

    _install_transport(monkeypatch, handler)
    assert asyncio.run(chat_completion(effective_local(), [{"role": "user", "content": "Hello"}])) == "Bonjour"
    assert len(calls) == 3
