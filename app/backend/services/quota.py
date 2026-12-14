from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.models import CreditLedger, QuotaUsageDaily, Role, SystemSetting, User


async def get_system_setting(db: AsyncSession, key: str, default: Any = None) -> Any:
    res = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
    row = res.scalar_one_or_none()
    return row.value_json if row is not None else default


async def get_today_date_key(db: AsyncSession) -> tuple[str, str]:
    tz_name = str(await get_system_setting(db, "timezone", "Asia/Tehran") or "Asia/Tehran")
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz_name = "Asia/Tehran"
        tz = ZoneInfo(tz_name)
    now_local = datetime.now(tz)
    return now_local.strftime("%Y-%m-%d"), tz_name


def estimate_prompt_credits(
    prompt: str,
    context_tokens: int = 0,
    has_images: bool = False,
    use_tools: bool = False,
    use_rag: bool = False,
    model_name: str = "",
) -> dict[str, Any]:
    """Gamified Quota Economy estimator: short, focused prompts cost fewer credits."""
    words = len(prompt.split())
    base_cost = 1 if words <= 40 else (2 if words <= 150 else (4 if words <= 400 else 6))
    ctx_cost = max(0, context_tokens // 1500)
    vision_cost = 2 if has_images else 0
    tool_cost = 1 if use_tools else 0
    rag_cost = 1 if use_rag else 0
    heavy_model = 2 if any(k in model_name.lower() for k in ("70b", "72b", "32b", "r1")) else 0

    concise_bonus = 1 if (words >= 3 and words <= 25 and context_tokens < 1000) else 0
    total = max(1, base_cost + ctx_cost + vision_cost + tool_cost + rag_cost + heavy_model - concise_bonus)
    return {
        "estimated_credits": total,
        "breakdown": {
            "base": base_cost,
            "context": ctx_cost,
            "vision": vision_cost,
            "tools": tool_cost,
            "rag": rag_cost,
            "model_tier": heavy_model,
            "concise_discount": -concise_bonus,
        },
    }


def effective_limits_for_user(user: User, role: Role) -> tuple[int, int]:
    msg_limit = (
        user.custom_daily_message_limit
        if user.custom_daily_message_limit is not None
        else role.daily_message_limit
    )
    credit_budget = (
        user.custom_daily_credit_budget
        if user.custom_daily_credit_budget is not None
        else role.daily_credit_budget
    )
    return int(msg_limit), int(credit_budget)


async def get_quota_status(db: AsyncSession, user: User) -> dict[str, Any]:
    date_key, tz_name = await get_today_date_key(db)
    quota_mode = str(await get_system_setting(db, "quota_mode", "both"))
    quota_policy = str(await get_system_setting(db, "quota_policy", "success_only"))
    msg_limit, credit_budget = effective_limits_for_user(user, user.role)

    res = await db.execute(
        select(QuotaUsageDaily).where(
            QuotaUsageDaily.user_id == user.id,
            QuotaUsageDaily.date_key == date_key,
        )
    )
    row = res.scalar_one_or_none()
    msgs_used = row.messages_used if row else 0
    credits_used = row.credits_used if row else 0
    tokens_in = row.tokens_in if row else 0
    tokens_out = row.tokens_out if row else 0

    total_credit_pool = -1 if credit_budget < 0 else credit_budget + max(0, user.bonus_credits)
    credits_remaining = -1 if total_credit_pool < 0 else max(0, total_credit_pool - credits_used)
    messages_remaining = -1 if msg_limit < 0 else max(0, msg_limit - msgs_used)

    return {
        "date_key": date_key,
        "timezone": tz_name,
        "quota_mode": quota_mode,
        "quota_policy": quota_policy,
        "daily_message_limit": msg_limit,
        "messages_used": msgs_used,
        "messages_remaining": messages_remaining,
        "daily_credit_budget": credit_budget,
        "bonus_credits": user.bonus_credits,
        "credits_used": credits_used,
        "credits_remaining": credits_remaining,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
    }


async def reserve_quota_atomic(
    db: AsyncSession,
    user: User,
    credits_cost: int,
) -> tuple[str, int]:
    """
    Atomically reserve 1 daily message + `credits_cost` in SQLite/SQL without race conditions.
    Returns (date_key, charged_bonus_credits).
    """
    if user.role.is_admin:
        date_key, _ = await get_today_date_key(db)
        await db.execute(
            text(
                "INSERT INTO quota_usage_daily (user_id, date_key, messages_used, credits_used, tokens_in, tokens_out) "
                "VALUES (:uid, :dk, 0, 0, 0, 0) ON CONFLICT(user_id, date_key) DO NOTHING"
            ),
            {"uid": user.id, "dk": date_key},
        )
        await db.execute(
            text(
                "UPDATE quota_usage_daily SET messages_used = messages_used + 1, credits_used = credits_used + :c "
                "WHERE user_id = :uid AND date_key = :dk"
            ),
            {"uid": user.id, "dk": date_key, "c": credits_cost},
        )
        await db.commit()
        return date_key, 0

    date_key, _ = await get_today_date_key(db)
    quota_mode = str(await get_system_setting(db, "quota_mode", "both"))
    msg_limit, credit_budget = effective_limits_for_user(user, user.role)

    # Ensure daily row exists atomically
    await db.execute(
        text(
            "INSERT INTO quota_usage_daily (user_id, date_key, messages_used, credits_used, tokens_in, tokens_out) "
            "VALUES (:uid, :dk, 0, 0, 0, 0) ON CONFLICT(user_id, date_key) DO NOTHING"
        ),
        {"uid": user.id, "dk": date_key},
    )

    # Build atomic conditional UPDATE so concurrent requests cannot exceed limit
    conditions = ["user_id = :uid", "date_key = :dk"]
    params: dict[str, Any] = {"uid": user.id, "dk": date_key, "cost": credits_cost}
    if quota_mode in ("messages", "both") and msg_limit >= 0:
        conditions.append("messages_used < :msg_limit")
        params["msg_limit"] = msg_limit
    if quota_mode in ("credits", "both") and credit_budget >= 0:
        # Check daily budget + current user bonus_credits
        conditions.append("(credits_used + :cost) <= (:credit_budget + :bonus)")
        params["credit_budget"] = credit_budget
        params["bonus"] = max(0, user.bonus_credits)

    where_clause = " AND ".join(conditions)
    result = await db.execute(
        text(
            f"UPDATE quota_usage_daily "
            f"SET messages_used = messages_used + 1, credits_used = credits_used + :cost "
            f"WHERE {where_clause}"
        ),
        params,
    )
    if result.rowcount == 0:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily message or credit quota exceeded.",
        )

    await db.commit()
    return date_key, 0


async def finalize_or_refund_quota(
    db: AsyncSession,
    user_id: int,
    date_key: str,
    credits_cost: int,
    tokens_in: int,
    tokens_out: int,
    success: bool,
) -> None:
    quota_policy = str(await get_system_setting(db, "quota_policy", "success_only"))
    if not success and quota_policy == "success_only":
        await db.execute(
            text(
                "UPDATE quota_usage_daily "
                "SET messages_used = MAX(0, messages_used - 1), "
                "credits_used = MAX(0, credits_used - :cost) "
                "WHERE user_id = :uid AND date_key = :dk"
            ),
            {"uid": user_id, "dk": date_key, "cost": credits_cost},
        )
    else:
        await db.execute(
            text(
                "UPDATE quota_usage_daily "
                "SET tokens_in = tokens_in + :tin, tokens_out = tokens_out + :tout "
                "WHERE user_id = :uid AND date_key = :dk"
            ),
            {"uid": user_id, "dk": date_key, "tin": tokens_in, "tout": tokens_out},
        )
    await db.commit()


async def grant_bonus_credits(
    db: AsyncSession,
    target_user: User,
    delta: int,
    reason: str,
    actor_user_id: int | None,
) -> int:
    new_balance = max(0, target_user.bonus_credits + delta)
    target_user.bonus_credits = new_balance
    db.add(
        CreditLedger(
            user_id=target_user.id,
            delta=delta,
            balance_after=new_balance,
            reason=reason,
            actor_user_id=actor_user_id,
        )
    )
    await db.commit()
    return new_balance
