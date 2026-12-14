# HamtaChat — 100% Offline, Portable AI Chatbot Platform

> **Language:** English | [فارسی (Persian)](./README.fa.md)

**HamtaChat** is a modern, self-hosted, **100% offline** and **portable** AI chat platform powered by **FastAPI**, **SQLAlchemy 2**, **SQLite**, and a bundled **React + TypeScript + Tailwind PWA** frontend (zero external CDNs, fonts, icons, or API calls).

All persistent state lives inside a single `./data` directory so the entire platform can be moved or backed up simply by copying one folder.

---

## Key Features

### Inference & Provider Abstraction
- Unified `LLMProvider` interface supporting **Ollama** (`/api/chat`, `/api/tags`, `/api/ps`, `/api/embed`), **vLLM** (OpenAI-compatible `/v1/chat/completions`, `/v1/models`, `/v1/embeddings`), and a built-in **Offline Demo (Mock)** fallback so you can evaluate the full system immediately even without a GPU.
- Multi-provider health checks, automatic model discovery, automatic fallback on failure, streaming SSE with `<think>` / `reasoning_content` separation, live stop/cancel, tool/function calling, structured JSON schema, and Vision image inputs.

### RBAC & Quota Economy
- Three-tier configurable RBAC (`default`: 3 msgs/day, `level2`: 10 msgs/day + RAG uploads, `admin`: unlimited) plus custom roles and per-user quota overrides.
- Atomic SQLite quota counters (race-condition free) with configurable timezone (default `Asia/Tehran`) and Jalali calendar UI support.
- Gamified **Quota Economy**: credit estimator before sending, concise-prompt discount, energy bar, and Admin bonus credit grants with ledger history.

### Live Admin Panel (Zero-Restart)
- Live LLM parameters (`temperature`, `top_p`, `top_k`, `min_p`, `repeat_penalty`, `num_ctx`, `max_tokens`, concurrency, timeouts).
- Presets, JSON Import/Export, full configuration **Version History & 1-Click Rollback**.
- User management (create/edit/delete/disable, password reset, **Force Logout** session revocation, open/invite-only/closed registration, Audit Logs, Prometheus `/metrics`, live GPU/VRAM & tok/s status).

### 10 Creative Features Implemented
1. **Conversation Git:** Tree-structured conversations — Fork at any message, switch branches, side-by-side Diff, and Merge.
2. **Multi-Model Arena:** Send a prompt to 2–4 models concurrently, compare side-by-side, vote, and track the Elo Leaderboard.
3. **Quota Economy:** Gamified energy credits, prompt cost preview, concise-prompt bonus, and admin credit transfers.
4. **Confidence & Evidence Lens:** Sentence-level claim verification against RAG chunks (`Grounded` / `Partial` / `Ungrounded`) + Self-Consistency check.
5. **Thinking Timeline:** Step-by-step reasoning/RAG/tool timeline where users can exclude a retrieved source and regenerate.
6. **Context Budget Visualizer:** Live token breakdown (`system`, `memories`, `rag_docs`, `history`, `prompt`) + 1-click extractive history compression.
7. **Adaptive Persona Router:** Automatically detects Code, Math, Writing, Analysis, or Vision queries, selects optimal persona/model/parameters with transparent explanation and manual override.
8. **Time-Travel & Replay:** Replay an existing conversation with a different model or temperature and compare answers side-by-side.
9. **Air-Gapped Knowledge Packs (`.hpack`):** Export/import documents + precomputed vectors + prompts in a single HMAC-SHA256 signed archive.
10. **Admin Copilot:** Natural-language bilingual (`FA` / `EN`) assistant in the Admin Panel with diff preview, confirmation, and Audit Log recording.

---

## Quick Start

### Option 1: Zero-Install Portable Bundle (No Python, No Docker, No Node.js, No Internet Required)
Download the self-contained archive for your OS from **GitHub Releases**:
- **Windows:** Download `HamtaChat-windows-portable-v*.zip`, extract it, and double-click `run.bat` (bundles embedded Python 3.11 + all packages + prebuilt UI).
- **Linux x86_64:** Download `HamtaChat-linux-portable-v*.tar.gz`, extract it, and run:
  ```bash
  chmod +x run.sh
  ./run.sh
  ```
Then open `http://localhost:8080` in your browser (or from any phone/tablet on your LAN via `http://<SERVER-IP>:8080`).

- **Default first-run Admin credentials:** `admin` / `Admin@123456` (you will be forced to change this password on first login).

### Option 2: Docker Compose (Single Command)
```bash
docker compose up -d --build
```
To include a bundled local Ollama container as well:
```bash
docker compose --profile ollama up -d --build
```

---

## Air-Gapped / Offline Deployment

1. **Portable Python Wheelhouse:** Download `HamtaChat-portable-v*.zip` and `HamtaChat-offline-wheels-v*.tar.gz` from GitHub Releases. Extract `wheelhouse/` next to `run.sh` / `run.bat` and run `./run.sh` — it automatically installs via `--no-index --find-links=./wheelhouse`.
2. **Offline Docker Image:**
   On an internet-connected machine:
   ```bash
   docker compose build
   docker save hamtachat-hamtachat:latest | gzip > hamtachat-image.tar.gz
   ```
   On the air-gapped server:
   ```bash
   docker load -i hamtachat-image.tar.gz
   docker compose up -d --no-build
   ```

---

## Configuring Ollama & vLLM
1. **Ollama** (running on host at `11434`):
   - In Admin Panel → **Providers**, ensure `Local Ollama` points to `http://localhost:11434` (or `http://host.docker.internal:11434` inside Docker) and click **Test Connection**.
2. **vLLM** (OpenAI-compatible server at `8000`):
   - Enable `Local vLLM`, set Base URL to `http://localhost:8000`, optionally enter your API key (encrypted at rest via Fernet), and click **Test Connection**.

---

## Backup & Restore (One Command)
```bash
# Backup entire ./data directory (SQLite DB, uploads, vectors, configs, logs)
python scripts/backup.py backup

# Restore from archive
python scripts/backup.py restore data/backups/hamtachat_backup_YYYYMMDD_HHMMSS.zip
```

---

## Running Tests & Quality Checks
```bash
# Lint
ruff check app tests scripts

# Unit + API + Security + Playwright E2E tests
pytest -v

# Build portable archive locally
python scripts/build_portable.py --version 1.0.0
```

---

## Troubleshooting
- **Startup logs & errors (`./logs/`):** Every run of `run.bat` or `run.sh` writes full startup diagnostics, dependency installation output, and server errors to `logs/run_YYYYMMDD_HHMMSS.log` as well as `logs/latest.log`. On Windows, if startup fails, `run.bat` pauses and prints the last 25 lines of the log automatically.
- **Port 8080 already in use:** Set `PORT=8090` in `.env` or environment before running `run.sh` / `run.bat` / `docker compose up`.
- **Docker cannot reach host Ollama:** Use `http://host.docker.internal:11434` as the Ollama Base URL in Admin Panel → Providers, and ensure Ollama listens on `0.0.0.0:11434` (`OLLAMA_HOST=0.0.0.0`).
- **Locked out after changing password or forgot password:** Delete `./data/db/hamtachat.db` (if fresh) or reset password via another Admin account.

## Documentation & Security
- [System Architecture, ERD & API Contract](./docs/ARCHITECTURE.md)
- [OWASP Top 10 Security Checklist](./docs/SECURITY_CHECKLIST.md)
