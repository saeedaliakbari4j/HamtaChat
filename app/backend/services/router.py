from __future__ import annotations

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.models import Persona, Role


def classify_prompt_intent(prompt: str, has_images: bool = False, has_rag: bool = False) -> tuple[str, str, str]:
    """Return (category, reason_fa, reason_en)."""
    low = prompt.lower()
    if has_images:
        return (
            "vision",
            "ورودی شامل تصویر است؛ حالت تحلیل بصری انتخاب شد.",
            "Image attachment detected; selected Vision analysis route.",
        )

    code_signals = (
        "```",
        "def ",
        "class ",
        "function ",
        "import ",
        "sql",
        "docker",
        "fastapi",
        "react",
        "typescript",
        "python",
        "کد",
        "برنامه",
        "باگ",
        "خطا",
        "api",
        "regex",
    )
    if any(sig in low for sig in code_signals):
        return (
            "code",
            "ساختار کد/برنامه‌نویسی تشخیص داده شد؛ temperature روی 0.15 تنظیم و پرسونای کد فعال شد.",
            "Coding intent detected; lowered temperature to 0.15 and selected Code Architect persona.",
        )

    math_signals = (
        "solve",
        "equation",
        "integral",
        "derivative",
        "matrix",
        "probability",
        "proof",
        "معادله",
        "انتگرال",
        "مشتق",
        "احتمال",
        "اثبات",
        "ریاضی",
        "محاسبه",
    )
    if any(sig in low for sig in math_signals) or re.search(r"\d+\s*[\+\-\*/\^=]\s*\d+", low):
        return (
            "math",
            "پرسش ریاضی/منطقی تشخیص داده شد؛ temperature=0.1 برای دقت محاسبات انتخاب شد.",
            "Math/logic intent detected; lowered temperature to 0.1 for precision.",
        )

    if has_rag or any(sig in low for sig in ("document", "pdf", "سند", "فایل", "مقایسه", "تحلیل", "analyze", "compare")):
        return (
            "analysis",
            "نیاز به تحلیل دقیق یا استناد به اسناد تشخیص داده شد؛ پرسونای تحلیل‌گر فعال شد.",
            "Analytical/evidence intent detected; selected Senior Analyst persona.",
        )

    writing_signals = (
        "write",
        "email",
        "essay",
        "story",
        "summarize",
        "translate",
        "بنویس",
        "ایمیل",
        "متن",
        "خلاصه",
        "ترجمه",
        "ویرایش",
        "انشا",
    )
    if any(sig in low for sig in writing_signals):
        return (
            "writing",
            "درخواست نگارشی/تولید محتوا تشخیص داده شد؛ پرسونای نویسنده فعال شد.",
            "Writing/editorial intent detected; selected Persian Writer persona.",
        )

    return (
        "general",
        "پرسش عمومی؛ تنظیمات متعادل پیش‌فرض اعمال شد.",
        "General conversation intent; balanced defaults selected.",
    )


async def route_request(
    db: AsyncSession,
    prompt: str,
    role: Role,
    available_models: list[dict[str, Any]],
    default_model: str,
    has_images: bool = False,
    has_rag: bool = False,
    override_model: str | None = None,
    override_persona_id: int | None = None,
    router_enabled: bool = True,
) -> dict[str, Any]:
    category, reason_fa, reason_en = classify_prompt_intent(prompt, has_images=has_images, has_rag=has_rag)

    # Allowed models check
    allowed_set = set(role.allowed_models_json or [])
    permitted_models = [
        m for m in available_models if not allowed_set or m["model"] in allowed_set
    ]
    if not permitted_models:
        permitted_models = available_models

    selected_model = override_model or default_model
    selected_provider: str | None = None

    if router_enabled and not override_model:
        if has_images:
            vis = [m for m in permitted_models if m.get("supports_vision")]
            if vis:
                selected_model = vis[0]["model"]
                selected_provider = vis[0]["provider_name"]
        elif category == "code":
            coders = [m for m in permitted_models if any(k in m["model"].lower() for k in ("coder", "code", "qwen", "deepseek"))]
            if coders:
                selected_model = coders[0]["model"]
                selected_provider = coders[0]["provider_name"]
        elif category == "math":
            reasoners = [m for m in permitted_models if m.get("supports_reasoning") or "math" in m["model"].lower()]
            if reasoners:
                selected_model = reasoners[0]["model"]
                selected_provider = reasoners[0]["provider_name"]

    if selected_provider is None:
        match = next((m for m in permitted_models if m["model"] == selected_model), None)
        if match:
            selected_provider = match["provider_name"]
        elif permitted_models:
            selected_model = permitted_models[0]["model"]
            selected_provider = permitted_models[0]["provider_name"]

    # Persona resolution
    persona: Persona | None = None
    if override_persona_id:
        p_res = await db.execute(select(Persona).where(Persona.id == override_persona_id))
        persona = p_res.scalar_one_or_none()
    if persona is None:
        slug_target = "analysis" if category == "vision" else category
        p_res = await db.execute(select(Persona).where(Persona.slug == slug_target))
        persona = p_res.scalar_one_or_none()
    if persona is None:
        p_res = await db.execute(select(Persona).where(Persona.slug == "general"))
        persona = p_res.scalar_one_or_none()

    param_overrides = dict(persona.default_params_json) if persona and router_enabled else {}
    return {
        "router_enabled": router_enabled,
        "overridden": bool(override_model or override_persona_id),
        "category": category,
        "selected_model": selected_model,
        "selected_provider": selected_provider,
        "persona_id": persona.id if persona else None,
        "persona_name": persona.name if persona else "Default",
        "persona_system_prompt": persona.system_prompt if persona else "",
        "param_overrides": param_overrides,
        "reason_fa": reason_fa,
        "reason_en": reason_en,
    }
