from __future__ import annotations

import os
from collections.abc import AsyncGenerator
from pathlib import Path

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.backend.config import reset_settings_cache
from app.backend.database import dispose_engine, get_session_factory, init_db
from app.backend.main import create_app
from app.backend.security import rate_limiter
from app.backend.seed import seed_initial_data


@pytest_asyncio.fixture()
async def test_app(tmp_path: Path) -> AsyncGenerator[tuple[AsyncClient, Path], None]:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    os.environ["DATA_DIR"] = str(data_dir)
    os.environ["DATABASE_URL"] = ""
    os.environ["SECRET_KEY"] = "test-secret-key-for-hamtachat-only-32bytes"
    os.environ["INITIAL_ADMIN_PASSWORD"] = "Admin@123456"
    reset_settings_cache()
    await dispose_engine()
    rate_limiter.clear()

    await init_db()
    factory = get_session_factory()
    async with factory() as db:
        await seed_initial_data(db)

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client, data_dir

    await dispose_engine()
    reset_settings_cache()


async def login_user(client: AsyncClient, username: str, password: str) -> dict[str, str]:
    resp = await client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    csrf = resp.cookies.get("hc_csrf_token") or resp.json().get("csrf_token", "")
    return {"x-csrf-token": csrf}


async def register_and_login(
    client: AsyncClient,
    username: str,
    password: str = "Password@123",
    invite_code: str | None = None,
) -> dict[str, str]:
    payload = {"username": username, "password": password, "email": f"{username}@local.test"}
    if invite_code:
        payload["invite_code"] = invite_code
    resp = await client.post("/api/auth/register", json=payload)
    assert resp.status_code == 201, resp.text
    csrf = resp.cookies.get("hc_csrf_token") or resp.json().get("csrf_token", "")
    return {"x-csrf-token": csrf}
