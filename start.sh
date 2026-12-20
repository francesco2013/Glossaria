#!/usr/bin/env bash
# Glossaria launcher: sets up the Python environment, builds the frontend when
# needed, and serves API + UI from one process.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

say() { printf '\033[1;33m[glossaria]\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31m[glossaria]\033[0m %s\n' "$*" >&2; exit 1; }

# Optional local secrets/runtime configuration (never committed).
if [ -f "$ROOT/.env" ]; then
  say "Loading optional environment configuration from .env"
  set -a
  # shellcheck disable=SC1091
  . "$ROOT/.env"
  set +a
fi

# Privacy: force these AFTER loading .env so a local file cannot switch
# telemetry back on. ONNX Runtime's native 1DS client reads
# ORT_DISABLE_TELEMETRY while onnxruntime is imported, so this must be exported
# before any Python/OCR/ONNX Runtime process starts. The app also calls
# onnxruntime.disable_telemetry_events() defensively at startup.
export ORT_DISABLE_TELEMETRY=1
export DO_NOT_TRACK=1
export HF_HUB_DISABLE_TELEMETRY=1
# Disable build-time update/version notifiers too (pip and npm).
export PIP_DISABLE_PIP_VERSION_CHECK=1
export NO_UPDATE_NOTIFIER=1
export npm_config_update_notifier=false

# ---------------------------------------------------------------------------
# Backend environment
# ---------------------------------------------------------------------------
PY="$ROOT/.venv/bin/python"
# A distribution upgrade can replace /usr/bin/python3 while a venv still
# contains packages compiled for the old Python minor version.
if [ -d "$ROOT/.venv" ] && { [ ! -x "$PY" ] || ! "$PY" -m pip --version >/dev/null 2>&1; }; then
  command -v python3 >/dev/null 2>&1 || fail "python3 was not found. Install Python before rebuilding the virtual environment."
  mkdir -p "$ROOT/tmp/venv-backups"
  BACKUP="$(mktemp -d "$ROOT/tmp/venv-backups/venv-XXXXXXXX")"
  say "The existing virtual environment is unusable. Preserving it in $BACKUP/.venv"
  mv "$ROOT/.venv" "$BACKUP/.venv"
fi
if [ ! -x "$PY" ]; then
  say "Creating Python virtual environment (.venv)…"
  command -v python3 >/dev/null 2>&1 || fail "python3 was not found. Install Python first."
  python3 -m venv "$ROOT/.venv"
fi

REQ="$ROOT/backend/requirements.txt"
STAMP="$ROOT/.venv/.glossaria-requirements.sha256"
if [ ! -f "$REQ" ]; then
  fail "backend/requirements.txt is missing."
fi
REQ_HASH="$("$PY" - "$REQ" <<'PYHASH'
import hashlib, sys
print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())
PYHASH
)"
if [ ! -f "$STAMP" ] || [ "$(cat "$STAMP" 2>/dev/null || true)" != "$REQ_HASH" ]; then
  say "Installing backend dependencies (first run may take a few minutes)…"
  "$PY" -m pip install --upgrade pip >/dev/null
  "$PY" -m pip install -r "$REQ"
  printf '%s\n' "$REQ_HASH" > "$STAMP"
fi

# ---------------------------------------------------------------------------
# Frontend build
# ---------------------------------------------------------------------------
FRONTEND="$ROOT/frontend"
if [ ! -f "$FRONTEND/package.json" ]; then
  fail "frontend/package.json is missing."
fi
need_install=0
if [ ! -d "$FRONTEND/node_modules" ]; then
  need_install=1
fi
need_build=0
if [ ! -f "$FRONTEND/dist/index.html" ]; then
  need_build=1
elif [ "$need_install" -eq 0 ] && find \
  "$FRONTEND/src" "$FRONTEND/index.html" "$FRONTEND/package.json" "$FRONTEND/package-lock.json" \
  "$FRONTEND/vite.config.ts" "$FRONTEND/tailwind.config.js" "$FRONTEND/postcss.config.js" \
  "$FRONTEND/tsconfig.json" -newer "$FRONTEND/dist/index.html" -print -quit 2>/dev/null | grep -q .; then
  need_build=1
fi

if [ "$need_install" -eq 1 ] || [ "$need_build" -eq 1 ]; then
  command -v npm >/dev/null 2>&1 || fail "Node.js/npm is needed to build the frontend (install Node 18+), or build frontend/dist elsewhere and copy it here."
  (
    cd "$FRONTEND"
    if [ "$need_install" -eq 1 ]; then
      say "Installing frontend dependencies…"
      if [ -f package-lock.json ]; then npm ci --no-audit --no-fund; else npm install --no-audit --no-fund; fi
    fi
    if [ "$need_build" -eq 1 ]; then
      say "Building frontend…"
      npm run build
    fi
  )
fi

# ---------------------------------------------------------------------------
# Run (API + built frontend) on one port
# ---------------------------------------------------------------------------
HOST="${GLOSSARIA_HOST:-127.0.0.1}"
PORT="${GLOSSARIA_PORT:-8000}"
say "Starting Glossaria at http://${HOST}:${PORT}"
exec "$PY" -m uvicorn app.main:app --app-dir "$ROOT/backend" --host "$HOST" --port "$PORT"
