from __future__ import annotations

import pytest
from httpx import AsyncClient

from tests.conftest import login_user, register_and_login


@pytest.mark.asyncio
async def test_admin_seed_and_forced_password_change(test_app):
    client, _ = test_app
    # First login as seeded admin
    headers = await login_user(client, "admin", "Admin@123456")

    # Normal endpoints must be blocked until password is changed
    blocked = await client.get("/api/conversations")
    assert blocked.status_code == 403
    assert blocked.headers.get("x-must-change-password") == "true"

    # Change password
    ch_resp = await client.post(
        "/api/auth/change-password",
        json={"current_password": "Admin@123456", "new_password": "NewStrongPassword@99"},
        headers=headers,
    )
    assert ch_resp.status_code == 200
    assert ch_resp.json()["user"]["must_change_password"] is False

    # Now admin routes work
    users_resp = await client.get("/api/admin/users")
    assert users_resp.status_code == 200
    assert any(u["username"] == "admin" for u in users_resp.json())


@pytest.mark.asyncio
async def test_csrf_enforcement_and_force_logout(test_app):
    client, _ = test_app
    # Register normal user
    u_headers = await register_and_login(client, "alice")

    # Mutating request without CSRF header must fail with 403
    no_csrf = await client.post("/api/conversations", json={"title": "No CSRF"})
    assert no_csrf.status_code == 403

    # With CSRF header it succeeds
    with_csrf = await client.post("/api/conversations", json={"title": "With CSRF"}, headers=u_headers)
    assert with_csrf.status_code == 201

    # Admin logs in in separate cookie jar? Let's test via admin client
    # Use a fresh AsyncClient to keep Alice's cookies intact while admin force-logouts Alice
    from httpx import ASGITransport

    from app.backend.main import create_app

    admin_transport = ASGITransport(app=create_app())
    async with AsyncClient(transport=admin_transport, base_url="http://testserver") as admin_client:
        a_headers = await login_user(admin_client, "admin", "Admin@123456")
        await admin_client.post(
            "/api/auth/change-password",
            json={"current_password": "Admin@123456", "new_password": "AdminChanged@123"},
            headers=a_headers,
        )
        users = (await admin_client.get("/api/admin/users")).json()
        alice_id = next(u["id"] for u in users if u["username"] == "alice")
        fl = await admin_client.post(f"/api/admin/users/{alice_id}/force-logout", headers=a_headers)
        assert fl.status_code == 200
        assert fl.json()["revoked_sessions"] >= 1

    # Alice's session must now be rejected
    after = await client.get("/api/conversations")
    assert after.status_code == 401


@pytest.mark.asyncio
async def test_invite_only_registration_flow(test_app):
    client, _ = test_app
    a_headers = await login_user(client, "admin", "Admin@123456")
    await client.post(
        "/api/auth/change-password",
        json={"current_password": "Admin@123456", "new_password": "AdminChanged@123"},
        headers=a_headers,
    )
    # Switch registration to invite_only
    sys_upd = await client.patch(
        "/api/admin/system-settings",
        json={"registration_mode": "invite_only"},
        headers=a_headers,
    )
    assert sys_upd.status_code == 200

    # Create invite for level2 role
    roles = (await client.get("/api/admin/roles")).json()
    lvl2_id = next(r["id"] for r in roles if r["name"] == "level2")
    inv_resp = await client.post(
        "/api/admin/invites",
        json={"role_id": lvl2_id, "max_uses": 1, "expires_hours": 24},
        headers=a_headers,
    )
    assert inv_resp.status_code == 201
    invite_code = inv_resp.json()["code"]

    # Logout admin
    await client.post("/api/auth/logout", headers=a_headers)

    # Registration without invite fails
    fail_reg = await client.post("/api/auth/register", json={"username": "bob", "password": "Password@123"})
    assert fail_reg.status_code == 403

    # Registration with invite succeeds and assigns level2 role
    ok_reg = await client.post(
        "/api/auth/register",
        json={"username": "bob", "password": "Password@123", "invite_code": invite_code},
    )
    assert ok_reg.status_code == 201
    assert ok_reg.json()["user"]["role"]["name"] == "level2"
