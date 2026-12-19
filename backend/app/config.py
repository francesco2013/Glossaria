"""Runtime paths and environment-driven settings for the Glossaria backend."""

from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_DIR = BACKEND_DIR.parent


def _data_dir() -> Path:
    raw = os.environ.get("GLOSSARIA_DATA_DIR")
    if raw:
        return Path(raw).expanduser().resolve()
    return BACKEND_DIR / "data"


def _int_env(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, "").strip())
        return value if value > 0 else default
    except ValueError:
        return default


def get_data_dir() -> Path:
    return _data_dir()


def get_config_path() -> Path:
    return get_data_dir() / "config.json"


def get_database_path() -> Path:
    return get_data_dir() / "glossaria.sqlite3"


def get_frontend_dist() -> Path:
    raw = os.environ.get("GLOSSARIA_FRONTEND_DIST")
    if raw:
        return Path(raw).expanduser().resolve()
    return PROJECT_DIR / "frontend" / "dist"


MAX_UPLOAD_BYTES = _int_env("GLOSSARIA_MAX_UPLOAD_MB", 40) * 1024 * 1024
MAX_TEXT_CHARS = _int_env("GLOSSARIA_MAX_TEXT_CHARS", 2_000_000)
CORS_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "GLOSSARIA_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    ).split(",")
    if origin.strip()
]
