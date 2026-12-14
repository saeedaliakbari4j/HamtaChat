# HamtaChat — System Architecture, ERD & API Contract

> **Language:** English | [فارسی](./ARCHITECTURE.fa.md)

## 1. Architectural Goals & Design Decisions
1. **100% Offline & Air-Gapped Ready**: Zero external CDNs, fonts, scripts, or icon packs. Fonts (`Vazirmatn`, `JetBrains Mono`), icons (`lucide-react`), math (`katex`), syntax highlighting (`highlight.js`), and diagrams (`mermaid`) are bundled directly into `app/static/` via Vite.
2. **Single-Process Portable Deployment**: FastAPI serves both the REST/SSE API (`/api/*`, `/health`, `/metrics`) and the built React PWA SPA (`/*`). All persistent data resides strictly inside `./data/` (`db/`, `uploads/`, `vectors/`, `models-config/`, `logs/`, `knowledge-packs/`, `backups/`).
3. **Database Choice**: SQLAlchemy 2.0 async with `aiosqlite` (`WAL` mode + `busy_timeout=5000` + `foreign_keys=ON`) for zero-dependency portability, cleanly upgradeable to PostgreSQL via `DATABASE_URL` + Alembic migrations.
4. **Vector Storage Choice**: Embedded SQLite vector store (`./data/vectors/vectors.sqlite`) paired with `numpy` float32 cosine similarity + bilingual Unicode Okapi BM25 + RRF fusion + local MMR reranker. No external vector daemon or heavy C++ build required, guaranteeing instant portability across Windows/Linux/Docker.
5. **Inference Abstraction**: Unified `LLMProvider` interface supporting **Ollama**, **vLLM (OpenAI-compatible)**, and a deterministic **Offline Demo (Mock)** fallback so the platform can be evaluated and tested immediately even before connecting a GPU inference server.

## 2. Component Diagram

```mermaid
flowchart TB
    Client["Browser / Mobile PWA\n(React + TS + Tailwind + RTL/LTR + Local Assets)"]
    Client -->|"REST / SSE / Cookies + CSRF"| FastAPI

    subgraph Server["Single-Process FastAPI Application"]
        FastAPI["FastAPI + Security/RateLimit Middleware"]
        Auth["Auth & RBAC\n(Argon2id, JWT httpOnly, Sessions)"]
        Quota["Atomic Quota Economy\n(TZ-aware SQLite Atomic Update + Credit Ledger)"]
        Router["Adaptive Persona Router"]
        CtxBudget["Context Budget Visualizer & Compressor"]
        ChatOrch["Chat Orchestrator & Timeline"]
        Evidence["Confidence & Evidence Lens + Self-Consistency"]
        Arena["Multi-Model Arena & Elo"]
        Copilot["Admin Copilot (2-Phase Propose/Execute)"]
        RAG["Offline RAG + Hybrid Search + .hpack Packs"]
        Tools["Sandboxed Tools + MCP Client"]
        Voice["Offline Voice (faster-whisper + Piper)"]
        ProvMgr["Provider Manager (Concurrency, Fallback, Cancel)"]

        FastAPI --> Auth
        FastAPI --> Quota
        FastAPI --> ChatOrch
        FastAPI --> Arena
        FastAPI --> Copilot
        FastAPI --> RAG
        FastAPI --> Voice
        ChatOrch --> Router
        ChatOrch --> CtxBudget
        ChatOrch --> Tools
        ChatOrch --> Evidence
        ChatOrch --> ProvMgr
    end

    subgraph DataDir["./data (Portable Volume)"]
        DB["./data/db/hamtachat.db"]
        Vec["./data/vectors/vectors.sqlite"]
        Uploads["./data/uploads/"]
        Packs["./data/knowledge-packs/"]
        Logs["./data/logs/"]
    end

    subgraph Inference["Local Inference Backends"]
        Ollama["Ollama (/api/chat, /api/tags, /api/ps)"]
        VLLM["vLLM OpenAI (/v1/chat/completions, /v1/models)"]
        Mock["Offline Mock Provider"]
    end

    ProvMgr --> Ollama
    ProvMgr --> VLLM
    ProvMgr --> Mock
    Auth --> DB
    Quota --> DB
    RAG --> Vec
    RAG --> Uploads
    RAG --> Packs
    FastAPI --> Logs
```

## 3. Entity-Relationship Diagram (ERD)

```mermaid
erDiagram
    ROLES ||--o{ USERS : assigns
    USERS ||--o{ USER_SESSIONS : owns
    USERS ||--o{ QUOTA_USAGE_DAILY : tracks
    USERS ||--o{ CREDIT_LEDGER : records
    USERS ||--o{ CONVERSATIONS : owns
    USERS ||--o{ FOLDERS : organizes
    FOLDERS ||--o{ CONVERSATIONS : contains
    CONVERSATIONS ||--o{ MESSAGES : holds
    MESSAGES ||--o{ MESSAGES : "parent_id (Conversation Git)"
    USERS ||--o{ DOCUMENTS : uploads
    DOCUMENTS ||--o{ DOCUMENT_CHUNKS : splits
    USERS ||--o{ ARENA_MATCHES : evaluates
    USERS ||--o{ USER_MEMORIES : stores
    USERS ||--o{ PROMPT_TEMPLATES : authors
    USERS ||--o{ AUDIT_LOGS : triggers

    ROLES {
        int id PK
        string name UK
        string display_name
        int daily_message_limit
        int daily_credit_budget
        bool can_upload_rag
        bool can_use_arena
        bool can_use_tools
        bool is_admin
        json allowed_models_json
    }

    USERS {
        int id PK
        string username UK
        string email
        string password_hash
        int role_id FK
        bool is_active
        bool must_change_password
        int custom_daily_message_limit
        int custom_daily_credit_budget
        int bonus_credits
        bool memory_enabled
        string preferred_language
        string theme
    }

    CONVERSATIONS {
        int id PK
        int user_id FK
        int folder_id FK
        string title
        bool is_pinned
        string share_token UK
        int active_leaf_message_id
        int persona_id
        string model_override
        bool router_enabled
    }

    MESSAGES {
        int id PK
        int conversation_id FK
        int parent_id FK
        string branch_name
        string role
        text content
        text thinking_content
        json citations_json
        json evidence_json
        json timeline_json
        json router_meta_json
        string model_used
        int tokens_in
        int tokens_out
        int credits_charged
    }
```

## 4. API Contract Summary

| Domain | Endpoints | Notes |
|---|---|---|
| **Auth** | `POST /api/auth/login`, `POST /api/auth/register`, `POST /api/auth/logout`, `POST /api/auth/refresh`, `POST /api/auth/change-password`, `GET /api/auth/me`, `PATCH /api/auth/preferences` | httpOnly JWT cookies + CSRF token header |
| **Chat & Creative AI** | `POST /api/chat/stream` (SSE), `POST /api/chat/cancel/{stream_id}`, `POST /api/chat/regenerate-with-overrides`, `POST /api/chat/evidence-analyze`, `POST /api/chat/self-consistency`, `POST /api/chat/context-budget`, `POST /api/chat/compress-history`, `POST /api/chat/route-preview` | Streaming thinking/content/tools/timeline/evidence |
| **Conversations & Git** | `GET/POST /api/conversations`, `GET/PATCH/DELETE /api/conversations/{id}`, `GET /api/conversations/search`, `POST /api/conversations/{id}/share`, `GET /api/share/{token}`, `GET /api/conversations/{id}/export`, `GET /api/conversations/{id}/tree`, `POST /api/conversations/{id}/fork`, `POST /api/conversations/{id}/switch-branch`, `GET /api/conversations/{id}/diff`, `POST /api/conversations/{id}/merge`, `POST /api/conversations/{id}/replay` | Tree branching, side-by-side diff, merge, time-travel replay |
| **Folders** | `GET/POST /api/folders`, `PATCH/DELETE /api/folders/{id}` | Conversation organization |
| **RAG & Knowledge Packs** | `GET/POST /api/rag/documents`, `DELETE /api/rag/documents/{id}`, `POST /api/rag/search`, `POST /api/rag/packs/export`, `POST /api/rag/packs/import` | Signed `.hpack` air-gapped transfer |
| **Arena** | `POST /api/arena/run`, `POST /api/arena/vote`, `GET /api/arena/leaderboard`, `GET /api/arena/history` | Concurrent 2–4 model battles + Elo |
| **Quota Economy** | `GET /api/quota/me`, `POST /api/quota/estimate`, `GET /api/quota/ledger` | TZ-aware atomic counter + energy credits |
| **Extras & Voice** | `GET/POST/DELETE /api/prompts`, `GET/POST/PATCH/DELETE /api/memories`, `GET /api/personas`, `GET /api/tools`, `POST /api/tools/test`, `GET /api/voice/status`, `POST /api/voice/stt`, `POST /api/voice/tts` | Offline STT/TTS, MCP & built-in tools |
| **Admin** | `/api/admin/users/*`, `/api/admin/roles/*`, `/api/admin/invites/*`, `/api/admin/quota/grant`, `/api/admin/providers/*`, `/api/admin/llm-settings/*`, `/api/admin/presets/*`, `/api/admin/personas/*`, `/api/admin/mcp/*`, `/api/admin/live-status`, `/api/admin/analytics`, `/api/admin/audit-logs`, `/api/admin/copilot/propose`, `/api/admin/copilot/execute`, `/api/admin/backup` | Live updates without restart |
| **Observability** | `GET /health`, `GET /metrics` | Prometheus metrics + health check |

## 5. Reasonable Assumptions Documented
- First-run admin account defaults to `admin` / `Admin@123456` (configurable via `INITIAL_ADMIN_PASSWORD`) with `must_change_password=True` enforced by backend until changed.
- Offline Demo (`Mock`) provider is seeded at lowest priority (`priority=99`) so the full application works out-of-the-box without requiring an active GPU on first boot; Admins can disable it or configure Ollama/vLLM in one click.
- Default timezone is `Asia/Tehran` and Quota Economy tracks both daily message count and energy credits (`both` mode, configurable by Admin).
