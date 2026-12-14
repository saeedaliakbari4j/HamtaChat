#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

mkdir -p logs data/db data/uploads data/vectors data/models-config data/logs data/knowledge-packs data/backups
STAMP="$(date +%Y%m%d_%H%M%S)"
LOG_FILE="logs/run_${STAMP}.log"
LATEST_LOG="logs/latest.log"

exec > >(tee -a "$LOG_FILE") 2>&1
trap 'cp -f "$LOG_FILE" "$LATEST_LOG" 2>/dev/null || true' EXIT

echo "[HamtaChat] Starting at $(date -Iseconds)"
echo "[HamtaChat] Log file: ${ROOT_DIR}/${LOG_FILE}"

if [ ! -f ".env" ] && [ -f ".env.example" ]; then
  cp .env.example .env
  echo "[HamtaChat] Created .env from .env.example"
fi

# 1) True zero-install portable mode (bundled relocatable Python runtime in ./runtime)
if [ -x "runtime/bin/python3" ]; then
  echo "[HamtaChat] Using bundled portable Python runtime (100% offline, zero-install)."
  export PYTHONNOUSERSITE=1
  ./runtime/bin/python3 scripts/launch.py --log-file "$LOG_FILE"
  exit $?
fi

# 2) Developer / raw-repo fallback (.venv or offline ./wheelhouse)
PYTHON_BIN="${PYTHON_BIN:-}"
if [ -z "$PYTHON_BIN" ]; then
  if command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="python3"
  elif command -v python >/dev/null 2>&1; then
    PYTHON_BIN="python"
  else
    echo "[HamtaChat] ERROR: Python 3.11+ is required (or download HamtaChat-linux-portable-*.tar.gz)." >&2
    exit 1
  fi
fi

if [ ! -d ".venv" ]; then
  echo "[HamtaChat] Creating virtual environment..."
  "$PYTHON_BIN" -m venv .venv
fi

if ! .venv/bin/python -c "import fastapi, uvicorn, sqlalchemy, aiosqlite" >/dev/null 2>&1; then
  if [ -d "./wheelhouse" ]; then
    echo "[HamtaChat] Installing dependencies from offline ./wheelhouse..."
    .venv/bin/python -m pip install --no-index --find-links=./wheelhouse -r requirements.txt
  else
    echo "[HamtaChat] Installing Python dependencies..."
    .venv/bin/python -m pip install -r requirements.txt
  fi
fi

if [ ! -f "app/static/index.html" ] && [ -d "app/frontend" ] && command -v npm >/dev/null 2>&1; then
  echo "[HamtaChat] Building frontend bundle..."
  (cd app/frontend && npm ci && npm run build)
fi

.venv/bin/python scripts/launch.py --log-file "$LOG_FILE"
