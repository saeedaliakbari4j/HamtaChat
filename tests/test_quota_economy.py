from __future__ import annotations

import asyncio

import pytest
from httpx import HTTPStatusError
from sqlalchemy import select

from app.backend.database import get_session_factory
from app.backend.models import User
from app.backend.services.quota import estimate_prompt_credits, get_today_date_key, reserve_quota_atomic
from tests.conftest import login_user, register_and_login


@pytest.mark.asyncio
async def test_atomic_daily_quota_no_race_condition(test_app):
    """Fire 10 concurrent reservations for a Default role user (limit=3); exactly 3 must succeed."""
    client, _ = test_app
    await register_and_login(client, "quota_user")

    factory = get_session_factory()
    async with factory() as db:
        res = await db.execute(select(User).where(User.username == "quota_user"))
        user = res.scalar_one()
        user_id = user.id

    async def try_reserve() -> bool:
        async with factory() as session:
            u_res = await session.execute(select(User).where(User.id == user_id))
            u = u_res.scalar_one()
            try:
                await reserve_quota_atomic(session, u, credits_cost=2)
                return True
            except Exception as exc:
                if getattr(exc, "status_code", None) == 429:
                    return False
                if isinstance(exc, HTTPStatusError):
                    return False
                raise

    results = await asyncio.gather(*[try_reserve() for _ in range(10)])
    assert sum(1 for r in results if r) == 3
    assert sum(1 for r in results if not r) == 7


@pytest.mark.asyncio
async def test_quota_economy_estimator_and_admin_credit_grant(test_app):
    client, _ = test_app
    # Concise prompt gets discount vs long heavy prompt
    short_est = estimate_prompt_credits("سلام، خوبی؟ تست کوتاه")
    long_est = estimate_prompt_credits(" ".join(["word"] * 220), context_tokens=3200, has_images=True, use_tools=True)
    assert short_est["estimated_credits"] < long_est["estimated_credits"]

    u_headers = await register_and_login(client, "credit_user")
    q_before = (await client.get("/api/quota/me")).json()
    assert q_before["daily_message_limit"] == 3
    assert q_before["timezone"] == "Asia/Tehran"

    await client.post("/api/auth/logout", headers=u_headers)
    a_headers = await login_user(client, "admin", "Admin@123456")
    await client.post(
        "/api/auth/change-password",
        json={"current_password": "Admin@123456", "new_password": "AdminChanged@123"},
        headers=a_headers,
    )
    users = (await client.get("/api/admin/users")).json()
    cu_id = next(u["id"] for u in users if u["username"] == "credit_user")

    grant = await client.post(
        "/api/admin/quota/grant",
        json={"user_id": cu_id, "delta": 50, "reason": "Weekly energy gift"},
        headers=a_headers,
    )
    assert grant.status_code == 200
    assert grant.json()["bonus_credits"] == 50

    # Verify Tehran date key format
    factory = get_session_factory()
    async with factory() as db:
        dk, tz = await get_today_date_key(db)
        assert tz == "Asia/Tehran"
        assert len(dk) == 10
