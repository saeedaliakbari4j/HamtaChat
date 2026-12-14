#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
  echo "[HamtaChat] Created .env from .env.example"
fi

mkdir -p data/db data/uploads data/vectors data/models-config data/logs data/knowledge-packs data/backups

PYTHON_BIN="${PYTHON_BIN:-}"
if [ -z "$PYTHON_BIN" ]; then
  if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
  else
    echo "[HamtaChat] Error: Python 3.11+ is required." >&2
    exit 1
  fi
fi

if [ ! -d ".venv" ]; then
  echo "[HamtaChat] Creating virtual environment..."
  "$PYTHON_BIN" -m venv .venv
  if [ -d "./wheelhouse" ]; then
    echo "[HamtaChat] Installing dependencies from offline ./wheelhouse..."
    .venv/bin/pip install --no-index --find-links=./wheelhouse -r requirements.txt
  else
    echo "[HamtaChat] Installing Python dependencies..."
    .venv/bin/pip install -r requirements.txt
  fi
fi

# Build frontend only if static bundle is missing and node is present
if [ ! -f "app/static/index.html" ] && [ -d "app/frontend" ] && command -v npm >/dev/null 2>&1; then
  echo "[HamtaChat] Building frontend bundle..."
  (cd app/frontend && npm ci && npm run build)
fi

PORT="${PORT:-8080}"
HOST="${HOST:-0.0.0.0}"
echo "[HamtaChat] Starting server on http://${HOST}:${PORT}"
exec .venv/bin/uvicorn app.backend.main:app --host "$HOST" --port "$PORT"
