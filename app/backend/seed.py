from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.config import get_settings
from app.backend.models import (
    LLMPreset,
    LLMProviderConfig,
    LLMSettingsVersion,
    Persona,
    PromptTemplate,
    Role,
    SystemSetting,
    User,
)
from app.backend.security import hash_password

DEFAULT_LLM_SETTINGS: dict[str, Any] = {
    "default_provider": "Offline Demo (Mock)",
    "default_model": "hamta-offline-pro",
    "global_system_prompt": (
        "شما همتاچت (HamtaChat) هستید؛ یک دستیار هوش مصنوعی دقیق، امن و کاملاً آفلاین. "
        "به زبان کاربر (فارسی یا انگلیسی) پاسخ شفاف، ساختارمند و مستند بدهید."
    ),
    "temperature": 0.7,
    "top_p": 0.9,
    "top_k": 40,
    "min_p": 0.05,
    "repeat_penalty": 1.1,
    "presence_penalty": 0.0,
    "frequency_penalty": 0.0,
    "seed": None,
    "stop": [],
    "mirostat": 0,
    "num_ctx": 8192,
    "max_tokens": 2048,
    "max_input_tokens_per_message": 4096,
    "keep_alive": "10m",
    "max_concurrency": 8,
    "request_timeout_sec": 120,
    "auto_fallback": True,
    "adaptive_router_enabled": True,
}

DEFAULT_SYSTEM_SETTINGS: dict[str, Any] = {
    "timezone": "Asia/Tehran",
    "registration_mode": "open",  # open | invite_only | closed
    "quota_policy": "success_only",  # success_only | all_attempts
    "quota_mode": "both",  # messages | credits | both
    "enable_jalali_calendar": True,
}


async def seed_initial_data(db: AsyncSession) -> None:
    """Idempotently seed default roles, admin user, providers, settings, personas, and prompts."""
    settings = get_settings()

    # 1. Roles
    role_defs = [
        {
            "name": "default",
            "display_name": "Default (سطح ۱)",
            "daily_message_limit": 3,
            "daily_credit_budget": 30,
            "can_upload_rag": False,
            "can_use_arena": True,
            "can_use_tools": True,
            "is_admin": False,
            "allowed_models_json": [],
        },
        {
            "name": "level2",
            "display_name": "Level 2 (سطح ۲)",
            "daily_message_limit": 10,
            "daily_credit_budget": 100,
            "can_upload_rag": True,
            "can_use_arena": True,
            "can_use_tools": True,
            "is_admin": False,
            "allowed_models_json": [],
        },
        {
            "name": "admin",
            "display_name": "Admin (مدیر کل)",
            "daily_message_limit": -1,
            "daily_credit_budget": -1,
            "can_upload_rag": True,
            "can_use_arena": True,
            "can_use_tools": True,
            "is_admin": True,
            "allowed_models_json": [],
        },
    ]

    roles_by_name: dict[str, Role] = {}
    for rd in role_defs:
        res = await db.execute(select(Role).where(Role.name == rd["name"]))
        role = res.scalar_one_or_none()
        if role is None:
            role = Role(**rd)
            db.add(role)
            await db.flush()
        roles_by_name[rd["name"]] = role

    # 2. Initial Admin User
    admin_res = await db.execute(
        select(User).where(User.username == settings.INITIAL_ADMIN_USERNAME)
    )
    if admin_res.scalar_one_or_none() is None:
        admin_user = User(
            username=settings.INITIAL_ADMIN_USERNAME,
            email="admin@hamtachat.local",
            password_hash=hash_password(settings.INITIAL_ADMIN_PASSWORD),
            role_id=roles_by_name["admin"].id,
            is_active=True,
            must_change_password=True,
            preferred_language="fa",
            theme="dark",
        )
        db.add(admin_user)
        await db.flush()

    # 3. Default LLM Providers
    prov_count_res = await db.execute(select(LLMProviderConfig))
    if not prov_count_res.scalars().first():
        db.add_all(
            [
                LLMProviderConfig(
                    name="Local Ollama",
                    provider_type="ollama",
                    base_url="http://localhost:11434",
                    is_enabled=True,
                    priority=10,
                    is_default=False,
                    default_model="qwen2.5:7b",
                    timeout_sec=120,
                ),
                LLMProviderConfig(
                    name="Local vLLM",
                    provider_type="vllm",
                    base_url="http://localhost:8000",
                    is_enabled=False,
                    priority=20,
                    is_default=False,
                    default_model="Qwen/Qwen2.5-7B-Instruct",
                    timeout_sec=120,
                ),
                LLMProviderConfig(
                    name="Offline Demo (Mock)",
                    provider_type="mock",
                    base_url="mock://local",
                    is_enabled=True,
                    priority=99,
                    is_default=True,
                    default_model="hamta-offline-pro",
                    timeout_sec=30,
                ),
            ]
        )

    # 4. Initial LLM Settings Version
    ver_res = await db.execute(select(LLMSettingsVersion))
    if not ver_res.scalars().first():
        db.add(
            LLMSettingsVersion(
                version_num=1,
                config_json=dict(DEFAULT_LLM_SETTINGS),
                summary="Initial default configuration",
                is_active=True,
            )
        )

    # 5. Built-in Presets
    preset_res = await db.execute(select(LLMPreset))
    if not preset_res.scalars().first():
        db.add_all(
            [
                LLMPreset(
                    name="Balanced Persian/English",
                    description="General purpose balanced creativity and precision",
                    config_json={**DEFAULT_LLM_SETTINGS, "temperature": 0.7, "top_p": 0.9},
                ),
                LLMPreset(
                    name="Deterministic Code & Math",
                    description="Low temperature for accurate coding, JSON, and math",
                    config_json={**DEFAULT_LLM_SETTINGS, "temperature": 0.15, "top_p": 0.85, "top_k": 20},
                ),
                LLMPreset(
                    name="Creative Writing",
                    description="Higher diversity for brainstorming and storytelling",
                    config_json={**DEFAULT_LLM_SETTINGS, "temperature": 0.95, "top_p": 0.95, "repeat_penalty": 1.15},
                ),
            ]
        )

    # 6. Built-in Personas
    persona_defs = [
        {
            "name": "دستیار جامع (General)",
            "slug": "general",
            "category": "general",
            "icon": "Sparkles",
            "description": "همه‌کاره، دقیق و پاسخگو به فارسی و انگلیسی",
            "system_prompt": "You are a helpful, accurate offline AI assistant. Respond clearly in the user's language.",
            "default_params_json": {"temperature": 0.7, "top_p": 0.9},
            "is_builtin": True,
        },
        {
            "name": "معمار نرم‌افزار (Code Architect)",
            "slug": "code",
            "category": "code",
            "icon": "Code2",
            "description": "تخصصی در برنامه‌نویسی، دیباگ، معماری و امنیت کد",
            "system_prompt": (
                "You are a Principal Software Engineer. Provide clean, production-ready, well-typed code "
                "with edge-case handling and concise explanations."
            ),
            "default_params_json": {"temperature": 0.15, "top_p": 0.85, "top_k": 20},
            "is_builtin": True,
        },
        {
            "name": "حل‌گر ریاضی و منطق (Math & Logic)",
            "slug": "math",
            "category": "math",
            "icon": "Calculator",
            "description": "استدلال گام‌به‌گام ریاضی، فرمول‌های LaTeX و اثبات",
            "system_prompt": (
                "You are a Mathematician. Solve problems step-by-step, verify calculations carefully, "
                "and format formulas using LaTeX."
            ),
            "default_params_json": {"temperature": 0.1, "top_p": 0.8},
            "is_builtin": True,
        },
        {
            "name": "نویسنده و ویراستار فارسی",
            "slug": "writing",
            "category": "writing",
            "icon": "PenTool",
            "description": "نگارش حرفه‌ای فارسی، خلاصه‌سازی، ایمیل و مستندسازی",
            "system_prompt": (
                "تو یک نویسنده و ویراستار حرفه‌ای فارسی هستی. با رعایت کامل نگارش استاندارد فارسی، "
                "پاسخ‌های روان، دقیق و خوش‌ساخت تولید کن."
            ),
            "default_params_json": {"temperature": 0.8, "top_p": 0.92},
            "is_builtin": True,
        },
        {
            "name": "تحلیل‌گر داده و اسناد (Analyst)",
            "slug": "analysis",
            "category": "analysis",
            "icon": "BarChart3",
            "description": "تحلیل اسناد، جداول، مقایسه گزینه‌ها و استخراج شواهد",
            "system_prompt": (
                "You are a Senior Research & Data Analyst. Base claims strictly on provided evidence, "
                "cite sources accurately, and highlight uncertainty."
            ),
            "default_params_json": {"temperature": 0.3, "top_p": 0.88},
            "is_builtin": True,
        },
    ]
    for pd in persona_defs:
        p_res = await db.execute(select(Persona).where(Persona.slug == pd["slug"]))
        if p_res.scalar_one_or_none() is None:
            db.add(Persona(**pd))

    # 7. Built-in Prompt Library
    pt_res = await db.execute(select(PromptTemplate))
    if not pt_res.scalars().first():
        db.add_all(
            [
                PromptTemplate(
                    title="بررسی کد و امنیت (Code Review)",
                    category="code",
                    content="این قطعه کد را از نظر باگ، کارایی و امنیت (OWASP) بررسی کن:\n\n```{{language}}\n{{code}}\n```",
                    variables_json=["language", "code"],
                    is_shared=True,
                ),
                PromptTemplate(
                    title="خلاصه‌سازی مستندات (Document Summary)",
                    category="writing",
                    content="متن زیر را در ۵ نکته کلیدی به زبان {{lang}} خلاصه کن:\n\n{{text}}",
                    variables_json=["lang", "text"],
                    is_shared=True,
                ),
                PromptTemplate(
                    title="تحلیل SWOT تصمیم",
                    category="analysis",
                    content="برای موضوع «{{topic}}» یک تحلیل SWOT شامل نقاط قوت، ضعف، فرصت‌ها و تهدیدها در جدول Markdown بنویس.",
                    variables_json=["topic"],
                    is_shared=True,
                ),
            ]
        )

    # 8. System Settings
    for key, val in DEFAULT_SYSTEM_SETTINGS.items():
        s_res = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
        if s_res.scalar_one_or_none() is None:
            db.add(SystemSetting(key=key, value_json=val))

    await db.commit()
