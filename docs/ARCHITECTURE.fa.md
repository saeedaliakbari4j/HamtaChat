# معماری سیستم همتاچت (HamtaChat)، مدل داده و قرارداد API

> **زبان:** فارسی | [English](./ARCHITECTURE.md)

## ۱. اهداف معماری و تصمیمات طراحی
۱. **کاملاً آفلاین و آماده برای شبکه‌های ایزوله (Air-Gapped):** هیچ CDN، فونت، آیکون یا اسکریپت خارجی وجود ندارد. فونت فارسی `Vazirmatn`، فونت کد `JetBrains Mono`، آیکون‌های `lucide-react`، موتور فرمول `KaTeX`، رنگ‌آمیزی کد `highlight.js` و نمودارهای `Mermaid` همگی درون فایل‌های محلی `app/static/` باندل می‌شوند.
۲. **اجرای تک‌پردازشی و پورتابل (Single-Process):** سرور FastAPI هم APIهای REST/SSE (`/api/*`، `/health`، `/metrics`) و هم رابط وب React PWA را مستقیماً سرو می‌کند. تمام داده‌های پایدار فقط در پوشه `./data/` ذخیره می‌شوند تا کل سیستم با کپی یک پوشه قابل انتقال باشد.
۳. **دیتابیس:** SQLAlchemy 2.0 Async همراه با `aiosqlite` (با فعال‌سازی `WAL`، `busy_timeout=5000` و `foreign_keys=ON`) برای پورتابل بودن بدون وابستگی، و آماده ارتقا به PostgreSQL با تنظیم `DATABASE_URL` و Alembic.
۴. **ذخیره‌سازی برداری آفلاین:** پایگاه برداری تعبیه‌شده SQLite در `./data/vectors/vectors.sqlite` با شباهت کسینوسی `numpy` + جستجوی تمام‌متن Okapi BM25 با توکنایزر دوزبانه فارسی/انگلیسی + ترکیب رتبه‌بندی RRF و Reranker محلی.
۵. **لایه انتزاعی استنتاج (Provider Abstraction):** رابط واحد `LLMProvider` برای **Ollama**، **vLLM (سازگار با OpenAI)** و یک ارائه‌دهنده **Offline Demo (Mock)** با اولویت پایین‌ترین سطح برای تست فوری حتی بدون GPU.

## ۲. نمودار اجزای سیستم

```mermaid
flowchart TB
    Client["مرورگر دسکتاپ / موبایل PWA\n(React + TS + Tailwind + RTL/LTR)"]
    Client -->|"REST / SSE / httpOnly Cookies + CSRF"| FastAPI

    subgraph Server["سرویس یکپارچه FastAPI"]
        FastAPI["FastAPI + میان‌افزار امنیت و محدودیت نرخ"]
        Auth["احراز هویت و RBAC سه‌لایه\n(Argon2id, JWT, مدیریت نشست)"]
        Quota["اقتصاد سهمیه اتمیک\n(به‌روزرسانی اتمیک بر اساس Asia/Tehran)"]
        Router["مسیریاب هوشمند پرسونا و مدل"]
        CtxBudget["نمایشگر و فشرده‌ساز بودجه Context"]
        ChatOrch["ارکستراتور چت و تایم‌لاین تعاملی"]
        Evidence["عدسی شواهد و اطمینان پاسخ"]
        Arena["آرنا چندمدلی و رتبه‌بندی Elo"]
        Copilot["دستیار هوشمند ادمین (پیشنهاد + تایید)"]
        RAG["RAG آفلاین + جستجوی ترکیبی + بسته‌های .hpack"]
        Tools["ابزارهای ایزوله + کلاینت MCP"]
        Voice["صوت آفلاین (faster-whisper + Piper)"]
        ProvMgr["مدیر Providerها (صف، همزمانی، Fallback، لغو)"]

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

    subgraph DataDir["پوشه پورتابل ./data"]
        DB["./data/db/hamtachat.db"]
        Vec["./data/vectors/vectors.sqlite"]
        Uploads["./data/uploads/"]
        Packs["./data/knowledge-packs/"]
        Logs["./data/logs/"]
    end

    subgraph Inference["موتورهای استنتاج محلی"]
        Ollama["Ollama"]
        VLLM["vLLM OpenAI-Compatible"]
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

## ۳. مدل داده (ERD)
جداول اصلی شامل:
- `roles` و `users` و `user_sessions` و `invite_codes`: پیاده‌سازی RBAC سه‌لایه (`default` با ۳ پیام، `level2` با ۱۰ پیام و آپلود فایل، `admin` نامحدود)، سهمیه سفارشی هر کاربر، امکان تعریف نقش جدید، لغو نشست (Force Logout) و دعوت‌نامه.
- `quota_usage_daily` و `credit_ledger`: شمارش اتمیک پیام روزانه بر اساس منطقه زمانی قابل تنظیم (پیش‌فرض `Asia/Tehran`) و دفتر کل اعتبار انرژی.
- `llm_providers`، `llm_settings_versions`، `llm_presets`، `personas`، `system_settings`: تنظیمات زنده بدون نیاز به ری‌استارت با تاریخچه کامل نسخه‌ها و Rollback.
- `folders`، `conversations`، `messages`: ساختار درختی برای **Conversation Git** (شاخه‌بندی، Fork، Diff، Merge و Time-Travel Replay).
- `documents`، `document_chunks`: اسناد RAG و قطعات متنی با نگاشت بردارها و بسته‌های امضاشده `.hpack`.
- `arena_matches`، `arena_ratings`، `prompt_templates`، `user_memories`، `mcp_servers`، `audit_logs`، `usage_metrics`.

## ۴. خلاصه قرارداد API
- **احراز هویت (`/api/auth/*`):** ورود، ثبت‌نام، خروج، نوسازی توکن، تغییر اجباری رمز اول، پروفایل و ترجیحات زبان/تم.
- **چت و قابلیت‌های خلاقانه (`/api/chat/*`):** استریم SSE، لغو لحظه‌ای، بازتولید با مداخله در تایم‌لاین، تحلیل شواهد و خودسازگاری (Self-Consistency)، بودجه Context و فشرده‌سازی تاریخچه، پیش‌نمایش مسیریاب هوشمند.
- **مکالمات و گیت گفتگو (`/api/conversations/*`):** مدیریت پوشه، جستجوی تمام‌متن، اشتراک‌گذاری داخلی، خروجی MD/JSON/PDF، درخت مکالمه، Fork، تغییر شاخه، Diff، Merge و Replay.
- **دانش و بسته‌های ایزوله (`/api/rag/*`):** آپلود اسناد، جستجوی ترکیبی، ساخت و وارد کردن بسته‌های `.hpack` امضاشده با HMAC-SHA256.
- **آرنا (`/api/arena/*`)، سهمیه (`/api/quota/*`)، ابزارها و صوت (`/api/tools/*`, `/api/voice/*`)، پنل ادمین (`/api/admin/*`)** و متریک‌های Prometheus (`/metrics`).
