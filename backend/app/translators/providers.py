"""Provider presets, secure local key storage, and OpenAI-compatible HTTP calls."""

from __future__ import annotations

import asyncio
import json
import math
import os
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Mapping
from urllib.parse import urlparse

import httpx


class ProviderError(Exception):
    """Base error for provider configuration or API failures (never contains raw keys)."""

    def __init__(self, message: str, *, retryable: bool = False, status: int | None = None):
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.status = status


class ProviderCapacityError(ProviderError):
    """The input or output exceeded the model context window."""


class ProviderConfigError(ProviderError):
    pass


class ProviderAuthError(ProviderError):
    def __init__(self, message: str, *, status: int | None = None):
        super().__init__(message, retryable=False, status=status)


class ProviderKeyMissingError(ProviderConfigError):
    pass


# The old standalone "strata" provider is now folded into Custom / Local.
# Keep the id only so older config files can be migrated without losing their
# endpoint, model, or key.
LEGACY_STRATA_PROVIDER_ID = "strata"
LOCAL_COLD_START_DEFAULT_TIMEOUT = 600.0
LOCAL_COLD_START_CONNECT_TIMEOUT = 20.0


@dataclass(frozen=True)
class ProviderPreset:
    id: str
    name: str
    description: str
    base_url: str
    default_model: str
    models: list[str]
    api_key_required: bool
    env_vars: tuple[str, ...]
    base_url_editable: bool = False
    homepage: str = ""
    # Optional environment overrides for a preset's runtime defaults.
    env_base_url: str | None = None
    env_default_model: str | None = None
    env_label: str | None = None
    env_timeout: str | None = None
    # "cloud" for hosted APIs; "local" for OpenAI-compatible endpoints that
    # normally run on this machine or on a private network.
    kind: str = "cloud"
    # On-demand local servers may cold-start on the first request and need
    # much more generous connect/read timeouts than hosted APIs.
    cold_start: bool = False


PRESETS: dict[str, ProviderPreset] = {
    "deepseek": ProviderPreset(
        id="deepseek",
        name="DeepSeek",
        description="DeepSeek's own API with deepseek-chat and deepseek-reasoner.",
        base_url="https://api.deepseek.com/v1",
        default_model="deepseek-chat",
        models=["deepseek-chat", "deepseek-reasoner"],
        api_key_required=True,
        env_vars=("DEEPSEEK_API_KEY", "GLOSSARIA_DEEPSEEK_API_KEY"),
        homepage="https://platform.deepseek.com/api_keys",
    ),
    "openrouter": ProviderPreset(
        id="openrouter",
        name="OpenRouter",
        description="One key for hundreds of hosted models, with selectable or custom model IDs.",
        base_url="https://openrouter.ai/api/v1",
        default_model="openrouter/auto",
        models=[
            "openrouter/auto",
            "openai/gpt-4o-mini",
            "anthropic/claude-3.5-sonnet",
            "google/gemini-2.0-flash-001",
            "meta-llama/llama-3.3-70b-instruct",
            "deepseek/deepseek-chat",
        ],
        api_key_required=True,
        env_vars=("OPENROUTER_API_KEY", "GLOSSARIA_OPENROUTER_API_KEY"),
        homepage="https://openrouter.ai/keys",
    ),
    "xai": ProviderPreset(
        id="xai",
        name="xAI",
        description="Grok models from xAI's OpenAI-compatible API.",
        base_url="https://api.x.ai/v1",
        default_model="grok-3-mini",
        models=["grok-3-mini", "grok-3", "grok-4", "grok-2-1212"],
        api_key_required=True,
        env_vars=("XAI_API_KEY", "GLOSSARIA_XAI_API_KEY"),
        homepage="https://console.x.ai/",
    ),
    "custom": ProviderPreset(
        id="custom",
        name="Custom / Local",
        description=(
            "Any OpenAI-compatible endpoint: Ollama, LM Studio, vLLM, a local on-demand "
            "server, or a gateway."
        ),
        base_url="http://localhost:11434/v1",
        default_model="llama3.2",
        models=["llama3.2", "qwen2.5", "mistral", "gemma3"],
        api_key_required=False,
        env_vars=(
            "GLOSSARIA_CUSTOM_API_KEY",
            "GLOSSARIA_STRATA_API_KEY",
            "OPENAI_API_KEY",
            "OLLAMA_API_KEY",
            "CUSTOM_API_KEY",
        ),
        base_url_editable=True,
        homepage="https://ollama.com/",
        env_base_url="GLOSSARIA_STRATA_URL",
        env_default_model="GLOSSARIA_STRATA_MODEL",
        env_label="GLOSSARIA_STRATA_LABEL",
        env_timeout="GLOSSARIA_STRATA_TIMEOUT",
        kind="local",
        cold_start=True,
    ),
}

PROVIDER_ORDER = ["deepseek", "openrouter", "xai", "custom"]


def _normalize_base_url(value: str, *, editable: bool) -> str:
    url = (value or "").strip().rstrip("/")
    if not url:
        raise ProviderConfigError("Base URL cannot be empty.")
    if len(url) > 500:
        raise ProviderConfigError("Base URL is too long (maximum 500 characters).")
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ProviderConfigError("Base URL must start with http:// or https:// and include a host.")
    if parsed.username or parsed.password:
        raise ProviderConfigError("Base URL must not include credentials; use the API key field instead.")
    if parsed.fragment or parsed.query:
        raise ProviderConfigError("Base URL must not include a query string or fragment.")
    if editable and parsed.path in ("", "/"):
        url += "/v1"
    return url


def mask_key(key: str | None) -> str | None:
    """Return a masked indicator for a saved key; the raw key is never returned."""
    if not key:
        return None
    if len(key) <= 10:
        return "••••••••"
    return "••••••••" + key[-4:]


def _validate_api_key(value: str) -> str:
    key = value.strip()
    if any(ch.isspace() for ch in key):
        raise ProviderConfigError("API keys cannot contain whitespace or line breaks.")
    if len(key) > 8000:
        raise ProviderConfigError("API key is too long.")
    return key


def _env_lookup(
    env: Mapping[str, str], preset: ProviderPreset
) -> tuple[str | None, str | None]:
    for name in preset.env_vars:
        value = (env.get(name) or "").strip()
        if value:
            return value, name
    return None, None


def _safe_provider_entry(
    entry: Mapping[str, Any], *, base_url_editable: bool
) -> dict[str, Any]:
    """Keep only the safe, public-shape fields from a saved provider entry."""
    safe: dict[str, Any] = {}
    model = entry.get("model")
    if isinstance(model, str) and model.strip():
        safe["model"] = model.strip()[:300]
    api_key = entry.get("api_key")
    if isinstance(api_key, str) and api_key.strip():
        safe["api_key"] = api_key.strip()
    if base_url_editable:
        base_url = entry.get("base_url")
        if isinstance(base_url, str):
            try:
                safe["base_url"] = _normalize_base_url(base_url, editable=True)
            except ProviderConfigError:
                pass
    return safe


@dataclass
class EffectiveProvider:
    preset: ProviderPreset
    base_url: str
    model: str
    api_key: str | None = None
    key_source: str | None = None
    stored_key: bool = False
    key_env_var: str | None = None
    # The environment the provider was resolved with, used only for
    # non-secret runtime tuning such as local cold-start timeouts.
    env: Mapping[str, str] | None = field(default=None, repr=False, compare=False)

    @property
    def key_required(self) -> bool:
        return self.preset.api_key_required


@dataclass
class ProviderStore:
    """Loads/saves provider settings in a 0600 JSON file; env vars fill in missing keys."""

    path: Path
    env: Mapping[str, str] = field(default_factory=lambda: os.environ)
    _state: dict[str, Any] = field(default_factory=dict, init=False, repr=False)
    _loaded: bool = field(default=False, init=False, repr=False)
    _load_error: str | None = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self.path = Path(self.path)

    # -- internal state -------------------------------------------------
    def _default_state(self) -> dict[str, Any]:
        return {
            "version": 1,
            "active_provider": "deepseek",
            "providers": {},
            "onboarding_completed": False,
        }

    def _load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        self._state = self._default_state()
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("configuration root is not an object")
        except Exception as exc:
            self._load_error = f"Existing provider config could not be read ({type(exc).__name__})."
            return
        providers_raw = raw.get("providers")
        providers: dict[str, Any] = {}
        legacy_strata: dict[str, Any] | None = None
        if isinstance(providers_raw, dict):
            for pid, entry in providers_raw.items():
                if not isinstance(entry, dict):
                    continue
                if pid == LEGACY_STRATA_PROVIDER_ID:
                    legacy_strata = _safe_provider_entry(entry, base_url_editable=True)
                    continue
                if pid not in PRESETS:
                    continue
                providers[pid] = _safe_provider_entry(
                    entry, base_url_editable=PRESETS[pid].base_url_editable
                )
        legacy_active = raw.get("active_provider") == LEGACY_STRATA_PROVIDER_ID
        if legacy_strata is not None:
            # Strata used to be a separate provider. Fold its connection
            # details into Custom / Local so existing installs keep working.
            existing = providers.get("custom")
            if existing is None:
                providers["custom"] = legacy_strata
            elif legacy_active:
                providers["custom"] = {**existing, **legacy_strata}
            else:
                for key, value in legacy_strata.items():
                    existing.setdefault(key, value)
        raw_active = raw.get("active_provider")
        if raw_active == LEGACY_STRATA_PROVIDER_ID:
            raw_active = "custom"
        self._state = {
            "version": 1,
            "active_provider": raw_active if raw_active in PRESETS else "deepseek",
            "providers": providers,
            "onboarding_completed": bool(raw.get("onboarding_completed", False)),
        }
        # Permissions are tightened on load in case the file was created elsewhere.
        try:
            if self.path.exists():
                os.chmod(self.path, 0o600)
        except OSError:
            pass

    def _save(self) -> None:
        self._load()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.path.parent, 0o700)
        except OSError:
            pass
        if self._load_error and self.path.exists():
            # Preserve an unreadable previous config instead of silently overwriting it.
            backup = self.path.with_name(self.path.name + ".corrupt")
            try:
                backup.write_bytes(self.path.read_bytes())
                os.chmod(backup, 0o600)
            except OSError:
                pass
            self._load_error = None
        payload = json.dumps(self._state, ensure_ascii=False, indent=2) + "\n"
        fd, temp_name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(self.path.parent))
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp_name, self.path)
            os.chmod(self.path, 0o600)
        finally:
            if os.path.exists(temp_name):
                try:
                    os.unlink(temp_name)
                except OSError:
                    pass

    # -- queries --------------------------------------------------------
    def _entry(self, provider_id: str) -> dict[str, Any]:
        self._load()
        return dict(self._state.get("providers", {}).get(provider_id, {}))

    def _preset_base_url(self, preset: ProviderPreset) -> str:
        base_url = preset.base_url
        if preset.env_base_url:
            raw = (self.env.get(preset.env_base_url) or "").strip()
            if raw:
                try:
                    base_url = _normalize_base_url(raw, editable=True)
                except ProviderConfigError:
                    base_url = preset.base_url
        return base_url

    def _preset_default_model(self, preset: ProviderPreset) -> str:
        model = preset.default_model
        if preset.env_default_model:
            raw = (self.env.get(preset.env_default_model) or "").strip()
            if raw:
                model = raw
        return model

    def _preset_label(self, preset: ProviderPreset) -> str:
        label = preset.name
        if preset.env_label:
            raw = (self.env.get(preset.env_label) or "").strip()
            if raw:
                label = raw
        return label

    def _effective(self, preset: ProviderPreset, entry: dict[str, Any]) -> EffectiveProvider:
        base_url = self._preset_base_url(preset)
        if preset.base_url_editable and isinstance(entry.get("base_url"), str):
            base_url = entry["base_url"]
        default_model = self._preset_default_model(preset)
        model = entry.get("model") if isinstance(entry.get("model"), str) else default_model
        stored_key = entry.get("api_key") if isinstance(entry.get("api_key"), str) else None
        env_key, env_key_var = _env_lookup(self.env, preset)
        if stored_key:
            key, source = stored_key, "config"
        elif env_key:
            key, source = env_key, "environment"
        else:
            key, source = None, None
        return EffectiveProvider(
            preset=preset,
            base_url=base_url,
            model=model or default_model,
            api_key=key,
            key_source=source,
            stored_key=bool(stored_key),
            key_env_var=env_key_var if source == "environment" else None,
            env=self.env,
        )

    def active_provider_id(self) -> str:
        self._load()
        active = self._state.get("active_provider")
        return active if active in PRESETS else "deepseek"

    def is_onboarding_complete(self) -> bool:
        self._load()
        return bool(self._state.get("onboarding_completed", False))

    def set_onboarding_complete(self, complete: bool = True) -> bool:
        """Persist whether the first-run setup guide has been finished or skipped."""
        self._load()
        self._state["onboarding_completed"] = bool(complete)
        self._save()
        return bool(self._state["onboarding_completed"])

    def get_effective(self, provider_id: str) -> EffectiveProvider:
        preset = PRESETS.get(provider_id)
        if not preset:
            raise ProviderConfigError(f"Unknown provider '{provider_id}'.")
        return self._effective(preset, self._entry(provider_id))

    def active(self) -> EffectiveProvider:
        return self.get_effective(self.active_provider_id())

    def public_provider(self, provider_id: str) -> dict[str, Any]:
        preset = PRESETS[provider_id]
        effective = self.get_effective(provider_id)
        key_ok = bool(effective.api_key) or not preset.api_key_required
        default_base_url = self._preset_base_url(preset)
        default_model = self._preset_default_model(preset)
        default_models = list(preset.models)
        if default_model and default_model not in default_models:
            default_models.insert(0, default_model)
        return {
            "id": preset.id,
            "name": self._preset_label(preset),
            "description": preset.description,
            "base_url": effective.base_url,
            "default_base_url": default_base_url,
            "base_url_editable": preset.base_url_editable,
            "api_key_required": preset.api_key_required,
            "env_vars": list(preset.env_vars),
            "homepage": preset.homepage,
            "default_models": default_models,
            "default_model": default_model,
            "model": effective.model,
            "has_api_key": bool(effective.api_key),
            "api_key_masked": mask_key(effective.api_key),
            "key_origin": effective.key_source,
            "key_env_var": effective.key_env_var,
            "configured": key_ok and bool(effective.base_url) and bool(effective.model),
            "cold_start": preset.cold_start,
            "kind": preset.kind,
            "active": provider_id == self.active_provider_id(),
        }

    def public_state(self) -> dict[str, Any]:
        active_id = self.active_provider_id()
        return {
            "active_provider": active_id,
            "providers": [self.public_provider(pid) for pid in PROVIDER_ORDER],
            "config_warning": self._load_error,
            "onboarding_completed": self.is_onboarding_complete(),
        }

    # -- mutations ------------------------------------------------------
    def update(
        self,
        provider_id: str,
        *,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
        clear_api_key: bool = False,
    ) -> dict[str, Any]:
        preset = PRESETS.get(provider_id)
        if not preset:
            raise ProviderConfigError(f"Unknown provider '{provider_id}'.")
        self._load()
        providers = self._state.setdefault("providers", {})
        entry = dict(providers.get(provider_id, {}))
        if base_url is not None:
            if not preset.base_url_editable:
                normalized = _normalize_base_url(base_url, editable=False)
                if normalized != preset.base_url:
                    raise ProviderConfigError(
                        f"{preset.name} uses a fixed base URL; edit the Custom / Local provider for a proxy."
                    )
            else:
                entry["base_url"] = _normalize_base_url(base_url, editable=True)
        if model is not None:
            cleaned_model = model.strip()
            if not cleaned_model:
                raise ProviderConfigError("Model ID cannot be empty.")
            if len(cleaned_model) > 300 or any(ch in cleaned_model for ch in "\r\n\t"):
                raise ProviderConfigError("Model ID is invalid (maximum 300 characters, no line breaks).")
            entry["model"] = cleaned_model
        if clear_api_key:
            entry.pop("api_key", None)
        elif api_key is not None:
            cleaned_key = _validate_api_key(api_key)
            if cleaned_key:
                entry["api_key"] = cleaned_key
            else:
                entry.pop("api_key", None)
        providers[provider_id] = entry
        self._save()
        return self.public_provider(provider_id)

    def activate(self, provider_id: str) -> dict[str, Any]:
        if provider_id not in PRESETS:
            raise ProviderConfigError(f"Unknown provider '{provider_id}'.")
        self._load()
        self._state["active_provider"] = provider_id
        self._save()
        return self.public_provider(provider_id)

    def active_for_request(self, provider_id: str, model: str | None) -> EffectiveProvider:
        """Resolve the provider settings used for a translation job."""
        effective = self.get_effective(provider_id)
        if model and model.strip():
            effective = EffectiveProvider(
                preset=effective.preset,
                base_url=effective.base_url,
                model=model.strip(),
                api_key=effective.api_key,
                key_source=effective.key_source,
                stored_key=effective.stored_key,
                key_env_var=effective.key_env_var,
                env=effective.env,
            )
        if effective.preset.api_key_required and not effective.api_key:
            env_names = " or ".join(effective.preset.env_vars[:2])
            raise ProviderKeyMissingError(
                f"No API key is configured for {effective.preset.name}. Add one in Settings → Providers "
                f"or set {env_names}."
            )
        if not effective.base_url:
            raise ProviderConfigError(
                f"{effective.preset.name} does not have a base URL configured. "
                "Add one in Settings → Providers."
            )
        if not effective.model:
            raise ProviderConfigError(
                f"{effective.preset.name} does not have a model selected. "
                "Choose one in Settings → Providers."
            )
        return effective

    def build_effective(
        self,
        provider_id: str,
        *,
        base_url: str | None = None,
        model: str | None = None,
        api_key: str | None = None,
    ) -> EffectiveProvider:
        """Resolve a provider for a connection test or model lookup with optional draft overrides.

        Draft values are used only for this call; they are never written to disk.
        """
        preset = PRESETS.get(provider_id)
        if not preset:
            raise ProviderConfigError(f"Unknown provider '{provider_id}'.")
        effective = self.get_effective(provider_id)
        resolved_base = effective.base_url
        if base_url is not None and base_url.strip():
            normalized = _normalize_base_url(base_url, editable=preset.base_url_editable)
            if not preset.base_url_editable and normalized != preset.base_url:
                raise ProviderConfigError(
                    f"{preset.name} uses a fixed base URL; edit the Custom / Local provider for a proxy."
                )
            resolved_base = normalized
        resolved_model = effective.model
        if model is not None and model.strip():
            cleaned_model = model.strip()
            if len(cleaned_model) > 300 or any(ch in cleaned_model for ch in "\r\n\t"):
                raise ProviderConfigError("Model ID is invalid (maximum 300 characters, no line breaks).")
            resolved_model = cleaned_model
        resolved_key = effective.api_key
        resolved_source = effective.key_source
        if api_key is not None and api_key.strip():
            resolved_key = _validate_api_key(api_key)
            resolved_source = "draft"
        return EffectiveProvider(
            preset=preset,
            base_url=resolved_base,
            model=resolved_model,
            api_key=resolved_key,
            key_source=resolved_source,
            stored_key=effective.stored_key,
            key_env_var=effective.key_env_var,
            env=effective.env,
        )


# ---------------------------------------------------------------------------
# HTTP client
# ---------------------------------------------------------------------------

_transport_override: httpx.AsyncBaseTransport | None = None
_RETRY_STATUS = {408, 409, 425, 429, 500, 502, 503, 504, 520, 522, 524}


def _redact(text: str, key: str | None) -> str:
    value = text or ""
    if key:
        value = value.replace(key, "[redacted]")
    return value


def _clean_error_body(text: str, key: str | None) -> str:
    value = _redact(text or "", key)
    value = " ".join(value.split())
    return value[:400]


def _timeout_env_value(name: str, env: Mapping[str, str] | None) -> str:
    if env is not None:
        value = (env.get(name) or "").strip()
        if value:
            return value
    # Fall back to the process environment so tests and deployments can tune
    # the timeout even when a store was created with a narrower env mapping.
    return (os.environ.get(name) or "").strip()


def _read_timeout(provider: ProviderPreset, requested: float, env: Mapping[str, str] | None = None) -> float:
    if provider.cold_start:
        raw = _timeout_env_value(provider.env_timeout or "GLOSSARIA_STRATA_TIMEOUT", env)
        if raw:
            try:
                value = float(raw)
            except ValueError:
                value = 0.0
            if math.isfinite(value) and value > 0:
                return value
        return LOCAL_COLD_START_DEFAULT_TIMEOUT
    return requested


def _provider_timeout(
    provider: ProviderPreset | None,
    timeout: float,
    env: Mapping[str, str] | None = None,
) -> httpx.Timeout:
    if provider is not None and provider.cold_start:
        read_timeout = _read_timeout(provider, timeout, env)
        return httpx.Timeout(read_timeout, connect=min(LOCAL_COLD_START_CONNECT_TIMEOUT, read_timeout))
    return httpx.Timeout(timeout, connect=min(15.0, timeout))


def _make_client(
    timeout: float,
    *,
    provider: ProviderPreset | None = None,
    env: Mapping[str, str] | None = None,
) -> httpx.AsyncClient:
    transport = _transport_override
    return httpx.AsyncClient(timeout=_provider_timeout(provider, timeout, env), transport=transport)


def _request_error(provider: ProviderPreset, url: str, exc: Exception) -> ProviderError:
    if provider.cold_start:
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout)):
            return ProviderError(
                f"{provider.name} is unreachable or still starting; check that the host is awake.",
                retryable=True,
            )
        if isinstance(exc, httpx.TimeoutException):
            return ProviderError(
                f"{provider.name} did not respond in time. It may still be starting; "
                "check that the host is awake and try again.",
                retryable=True,
            )
        return ProviderError(
            f"Could not reach {provider.name}. Check that the host is awake and the base URL is correct.",
            retryable=True,
        )
    if isinstance(exc, httpx.TimeoutException):
        return ProviderError(
            f"{provider.name} did not respond in time. Check your connection or try a faster model.",
            retryable=True,
        )
    return ProviderError(
        f"Could not reach {provider.name} at {url}: {type(exc).__name__}. Check the base URL and network.",
        retryable=True,
    )


def _headers(provider: ProviderPreset, api_key: str | None) -> dict[str, str]:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    if provider.id == "openrouter":
        headers["HTTP-Referer"] = "http://localhost"
        headers["X-Title"] = "Glossaria"
    return headers


def _error_from_response(provider: ProviderPreset, response: httpx.Response, key: str | None) -> ProviderError:
    status = response.status_code
    detail = _clean_error_body(response.text, key)
    suffix = f" {provider.name} said: {detail}" if detail else ""
    if status in (401, 403):
        return ProviderAuthError(
            f"{provider.name} rejected the API key (HTTP {status}). Check the key in Settings → Providers.",
            status=status,
        )
    if status == 404:
        return ProviderError(
            f"{provider.name} returned HTTP 404. Check the base URL and model ID.{suffix}",
            retryable=False,
            status=status,
        )
    if status == 402:
        return ProviderError(
            f"{provider.name} reports that the account has insufficient credits (HTTP 402).{suffix}",
            retryable=False,
            status=status,
        )
    if status == 413 or (status == 400 and any(
        marker in detail.lower() for marker in (
            "context_length_exceeded", "context length", "context window",
            "maximum context", "too many tokens",
        )
    )):
        return ProviderCapacityError(
            f"{provider.name} rejected a request that exceeded the model context window.{suffix}",
            status=status,
        )
    if status == 429:
        return ProviderError(
            f"{provider.name} rate-limited the request (HTTP 429). Try again shortly or choose another model.{suffix}",
            retryable=True,
            status=status,
        )
    if status >= 500:
        return ProviderError(
            f"{provider.name} had a server error (HTTP {status}).{suffix}",
            retryable=True,
            status=status,
        )
    return ProviderError(
        f"{provider.name} rejected the request (HTTP {status}).{suffix}",
        retryable=status in _RETRY_STATUS,
        status=status,
    )


async def _request_with_retries(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    provider: ProviderPreset,
    api_key: str | None,
    headers: dict[str, str],
    json_body: dict[str, Any] | None = None,
    attempts: int = 3,
    request_timeout: float | None = None,
) -> httpx.Response:
    last_error: ProviderError | None = None
    for attempt in range(attempts):
        try:
            if request_timeout is not None:
                # Cold-start providers get an explicit application-level read
                # timeout in addition to httpx's transport timeout. This also
                # makes offline MockTransport tests deterministic.
                response = await asyncio.wait_for(
                    client.request(method, url, headers=headers, json=json_body),
                    timeout=request_timeout,
                )
            else:
                response = await client.request(method, url, headers=headers, json=json_body)
        except httpx.TimeoutException as exc:
            last_error = _request_error(provider, url, exc)
        except asyncio.TimeoutError:
            last_error = _request_error(provider, url, httpx.ReadTimeout("request timed out"))
        except httpx.RequestError as exc:
            last_error = _request_error(provider, url, exc)
        else:
            if response.status_code < 400:
                return response
            error = _error_from_response(provider, response, api_key)
            if not error.retryable:
                raise error
            last_error = error
            retry_after = response.headers.get("retry-after")
            if response.status_code == 429 or retry_after:
                delay: float | None = None
                if retry_after:
                    try:
                        delay = float(retry_after)
                    except ValueError:
                        try:
                            due = parsedate_to_datetime(retry_after)
                            if due.tzinfo is None:
                                due = due.replace(tzinfo=timezone.utc)
                            delay = (due - datetime.now(timezone.utc)).total_seconds()
                        except (TypeError, ValueError, OverflowError):
                            pass
                if attempt + 1 < attempts:
                    if delay is None or not math.isfinite(delay):
                        delay = 1.0 * (2**attempt)
                    await asyncio.sleep(min(60.0, max(0.0, delay)))
                    continue
        if attempt + 1 < attempts:
            await asyncio.sleep(min(8.0, 1.0 * (2**attempt)))
    assert last_error is not None
    raise last_error


def _extract_models(payload: Any) -> list[str]:
    models: list[str] = []
    if isinstance(payload, dict):
        candidates = payload.get("data")
        if candidates is None:
            candidates = payload.get("models")
    else:
        candidates = payload
    if isinstance(candidates, dict):
        candidates = list(candidates.values())
    if not isinstance(candidates, list):
        return []
    for item in candidates:
        model_id = None
        if isinstance(item, str):
            model_id = item
        elif isinstance(item, dict):
            for key in ("id", "name", "model"):
                value = item.get(key)
                if isinstance(value, str) and value.strip():
                    model_id = value.strip()
                    break
        if model_id and model_id not in models:
            models.append(model_id)
    return models


async def fetch_models(effective: EffectiveProvider, *, timeout: float = 20.0) -> list[str]:
    provider = effective.preset
    if not effective.base_url:
        raise ProviderConfigError(
            f"Enter a base URL for {provider.name} before loading models."
        )
    url = f"{effective.base_url.rstrip('/')}/models"
    headers = _headers(provider, effective.api_key)
    async with _make_client(timeout, provider=provider, env=effective.env) as client:
        request_timeout = _read_timeout(provider, timeout, effective.env) if provider.cold_start else None
        response = await _request_with_retries(
            client,
            "GET",
            url,
            provider=provider,
            api_key=effective.api_key,
            headers=headers,
            attempts=2,
            request_timeout=request_timeout,
        )
    try:
        payload = response.json()
    except Exception as exc:
        raise ProviderError(f"{provider.name} returned a non-JSON model list.") from exc
    models = _extract_models(payload)
    if not models:
        raise ProviderError(f"{provider.name} returned an empty model list. Enter a model ID manually.")
    return models[:600]


def _message_content(payload: Any) -> str | None:
    try:
        choice = payload["choices"][0]
        message = choice.get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict) and isinstance(item.get("text"), str):
                    parts.append(item["text"])
            content = "".join(parts)
        if isinstance(content, str):
            return content
        return None
    except Exception:
        return None


def _delta_content(choice: Any) -> str:
    if not isinstance(choice, dict):
        return ""
    delta = choice.get("delta")
    if not isinstance(delta, dict):
        return ""
    content = delta.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "".join(parts)
    return ""


def _parse_chat_json_payload(
    data: Any,
    *,
    effective: EffectiveProvider,
    allow_incomplete: bool,
) -> str:
    provider = effective.preset
    if isinstance(data, dict) and data.get("error"):
        error_value = data["error"]
        if isinstance(error_value, dict):
            message = str(error_value.get("message") or error_value.get("type") or "Unknown provider error")
        else:
            message = str(error_value)
        raise ProviderError(f"{provider.name} returned an error: {_clean_error_body(message, effective.api_key)}")
    content = _message_content(data)
    if content is None:
        if allow_incomplete:
            return ""
        raise ProviderError(
            f"{provider.name} returned no message content. Try a different model or check the provider status."
        )
    try:
        finish_reason = data["choices"][0].get("finish_reason")
    except Exception:
        finish_reason = None
    if finish_reason == "length":
        if allow_incomplete:
            return content
        raise ProviderCapacityError(
            f"{provider.name} cut the response off because it hit the model's output limit. "
            "Reduce the chunk size in settings or choose a model with a larger output window.",
            retryable=True,
        )
    return content


async def _stream_chat_with_retries(
    client: httpx.AsyncClient,
    url: str,
    *,
    effective: EffectiveProvider,
    headers: dict[str, str],
    json_body: dict[str, Any],
    attempts: int,
    request_timeout: float | None,
    allow_incomplete: bool,
    on_delta: Callable[[str], Awaitable[None]],
) -> str:
    provider = effective.preset
    api_key = effective.api_key
    last_error: ProviderError | None = None
    for attempt in range(attempts):
        received_any = False
        try:
            async def _run_once() -> tuple[str | None, ProviderError | None, float | None]:
                nonlocal received_any
                async with client.stream("POST", url, headers=headers, json=json_body) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        error = _error_from_response(provider, response, api_key)
                        if not error.retryable:
                            raise error
                        delay: float | None = None
                        retry_after = response.headers.get("retry-after")
                        if response.status_code == 429 or retry_after:
                            if retry_after:
                                try:
                                    delay = float(retry_after)
                                except ValueError:
                                    try:
                                        due = parsedate_to_datetime(retry_after)
                                        if due.tzinfo is None:
                                            due = due.replace(tzinfo=timezone.utc)
                                        delay = (due - datetime.now(timezone.utc)).total_seconds()
                                    except (TypeError, ValueError, OverflowError):
                                        pass
                            if delay is None or not math.isfinite(delay):
                                delay = 1.0 * (2**attempt)
                            delay = min(60.0, max(0.0, delay))
                        return None, error, delay

                    content_type = (response.headers.get("content-type") or "").lower()
                    if "text/event-stream" not in content_type:
                        await response.aread()
                        try:
                            data = response.json()
                        except Exception as exc:
                            raise ProviderError(
                                f"{provider.name} returned a response that was not valid JSON. Check the base URL; "
                                "it must point to an OpenAI-compatible API."
                            ) from exc
                        return (
                            _parse_chat_json_payload(
                                data, effective=effective, allow_incomplete=allow_incomplete
                            ),
                            None,
                            None,
                        )

                    parts: list[str] = []
                    finish_reason: str | None = None
                    async for raw_line in response.aiter_lines():
                        line = raw_line.strip()
                        if not line or not line.startswith("data:"):
                            continue
                        payload_text = line[5:].strip()
                        if not payload_text:
                            continue
                        if payload_text == "[DONE]":
                            break
                        try:
                            event = json.loads(payload_text)
                        except json.JSONDecodeError:
                            continue
                        if isinstance(event, dict) and event.get("error"):
                            error_value = event["error"]
                            if isinstance(error_value, dict):
                                message = str(
                                    error_value.get("message")
                                    or error_value.get("type")
                                    or "Unknown provider error"
                                )
                            else:
                                message = str(error_value)
                            raise ProviderError(
                                f"{provider.name} returned an error: {_clean_error_body(message, api_key)}"
                            )
                        choices = event.get("choices") if isinstance(event, dict) else None
                        if isinstance(choices, list) and choices:
                            choice = choices[0]
                            piece = _delta_content(choice)
                            if piece:
                                received_any = True
                                parts.append(piece)
                                await on_delta(piece)
                            if isinstance(choice, dict) and choice.get("finish_reason"):
                                finish_reason = str(choice["finish_reason"])
                    content = "".join(parts)
                    if not content and not received_any:
                        if allow_incomplete:
                            return "", None, None
                        raise ProviderError(
                            f"{provider.name} returned no message content. Try a different model or check the provider status."
                        )
                    if finish_reason == "length":
                        if allow_incomplete:
                            return content, None, None
                        raise ProviderCapacityError(
                            f"{provider.name} cut the response off because it hit the model's output limit. "
                            "Reduce the chunk size in settings or choose a model with a larger output window.",
                            retryable=True,
                        )
                    return content, None, None

            if request_timeout is not None:
                result, retry_err, retry_delay = await asyncio.wait_for(_run_once(), timeout=request_timeout)
            else:
                result, retry_err, retry_delay = await _run_once()
            if result is not None:
                return result
            assert retry_err is not None
            last_error = retry_err
            if attempt + 1 < attempts:
                await asyncio.sleep(retry_delay if retry_delay is not None else min(8.0, 1.0 * (2**attempt)))
                continue
        except ProviderError:
            raise
        except asyncio.CancelledError:
            raise
        except httpx.TimeoutException as exc:
            last_error = _request_error(provider, url, exc)
            if received_any or attempt + 1 >= attempts:
                raise last_error from exc
            await asyncio.sleep(min(8.0, 1.0 * (2**attempt)))
        except asyncio.TimeoutError as exc:
            last_error = _request_error(provider, url, httpx.ReadTimeout("request timed out"))
            if received_any or attempt + 1 >= attempts:
                raise last_error from exc
            await asyncio.sleep(min(8.0, 1.0 * (2**attempt)))
        except httpx.RequestError as exc:
            last_error = _request_error(provider, url, exc)
            if received_any or attempt + 1 >= attempts:
                raise last_error from exc
            await asyncio.sleep(min(8.0, 1.0 * (2**attempt)))
    assert last_error is not None
    raise last_error


async def chat_completion(
    effective: EffectiveProvider,
    messages: list[dict[str, str]],
    *,
    timeout: float = 180.0,
    max_tokens: int | None = None,
    attempts: int = 3,
    client: httpx.AsyncClient | None = None,
    allow_incomplete: bool = False,
    on_delta: Callable[[str], Awaitable[None]] | None = None,
) -> str:
    """Call an OpenAI-compatible /chat/completions endpoint and return assistant text."""
    provider = effective.preset
    if not effective.base_url:
        raise ProviderConfigError(
            f"Enter a base URL for {provider.name} before translating."
        )
    if not effective.model:
        raise ProviderConfigError(
            f"Choose a model for {provider.name} before translating."
        )
    url = f"{effective.base_url.rstrip('/')}/chat/completions"
    headers = _headers(provider, effective.api_key)
    use_stream = on_delta is not None
    if use_stream:
        headers["Accept"] = "text/event-stream, application/json"
    payload: dict[str, Any] = {
        "model": effective.model,
        "messages": messages,
        "stream": use_stream,
    }
    if max_tokens is not None:
        payload["max_tokens"] = max_tokens
    owns_client = client is None
    http_client = client or _make_client(timeout, provider=provider, env=effective.env)
    try:
        try:
            request_timeout = _read_timeout(provider, timeout, effective.env) if provider.cold_start else None
            if use_stream and on_delta is not None:
                return await _stream_chat_with_retries(
                    http_client,
                    url,
                    effective=effective,
                    headers=headers,
                    json_body=payload,
                    attempts=attempts,
                    request_timeout=request_timeout,
                    allow_incomplete=allow_incomplete,
                    on_delta=on_delta,
                )
            response = await _request_with_retries(
                http_client,
                "POST",
                url,
                provider=provider,
                api_key=effective.api_key,
                headers=headers,
                json_body=payload,
                attempts=attempts,
                request_timeout=request_timeout,
            )
        except ProviderError:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise ProviderError(
                f"Could not reach {provider.name} at {url}: {type(exc).__name__}.",
                retryable=True,
            ) from exc
    finally:
        if owns_client:
            await http_client.aclose()
    try:
        data = response.json()
    except Exception as exc:
        raise ProviderError(
            f"{provider.name} returned a response that was not valid JSON. Check the base URL; "
            "it must point to an OpenAI-compatible API."
        ) from exc
    return _parse_chat_json_payload(data, effective=effective, allow_incomplete=allow_incomplete)


async def test_connection(
    effective: EffectiveProvider, *, timeout: float = 45.0
) -> dict[str, Any]:
    """Validate credentials and model access with a models lookup and a tiny chat call."""
    provider = effective.preset
    if provider.api_key_required and not effective.api_key:
        return {
            "ok": False,
            "message": f"No API key is configured for {provider.name}. Enter a key first.",
            "latency_ms": None,
            "models_count": 0,
            "models": [],
        }
    started = time.perf_counter()
    models: list[str] = []
    try:
        try:
            models = await fetch_models(effective, timeout=min(timeout, 30.0))
        except ProviderAuthError as exc:
            return {
                "ok": False,
                "message": exc.message,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "models_count": 0,
                "models": [],
            }
        except ProviderError as exc:
            # Endpoints without a models route can still pass the chat test below.
            if exc.status not in (404, 405):
                return {
                    "ok": False,
                    "message": exc.message,
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                    "models_count": 0,
                    "models": [],
                }
            models = []
        model = (effective.model or provider.default_model).strip()
        if not model:
            return {
                "ok": True,
                "message": f"Connected to {provider.name}. {len(models)} model(s) available; choose a model.",
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "models_count": len(models),
                "models": models,
            }
        test_effective = EffectiveProvider(
            preset=effective.preset,
            base_url=effective.base_url,
            model=model,
            api_key=effective.api_key,
            key_source=effective.key_source,
            stored_key=effective.stored_key,
            key_env_var=effective.key_env_var,
            env=effective.env,
        )
        try:
            await chat_completion(
                test_effective,
                [
                    {
                        "role": "user",
                        "content": "Reply with the single word OK. Do not add anything else.",
                    }
                ],
                timeout=timeout,
                max_tokens=64,
                attempts=1,
                allow_incomplete=True,
            )
        except ProviderError as exc:
            return {
                "ok": False,
                "message": exc.message,
                "latency_ms": int((time.perf_counter() - started) * 1000),
                "models_count": len(models),
                "models": models,
            }
        return {
            "ok": True,
            "message": f"Connected to {provider.name}. Model '{model}' responded successfully.",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "models_count": len(models),
            "models": models,
        }
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # defensive: never leak keys or stack traces to the client
        return {
            "ok": False,
            "message": f"Connection test failed: {type(exc).__name__}",
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "models_count": len(models),
            "models": models,
        }
