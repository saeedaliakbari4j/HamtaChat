from __future__ import annotations

import json

import pytest

from scripts.backup import create_backup, restore_backup
from tests.conftest import login_user


@pytest.mark.asyncio
async def test_security_headers_secret_masking_and_exports(test_app):
    client, data_dir = test_app
    health = await client.get("/health")
    assert health.status_code == 200
    assert health.headers.get("x-content-type-options") == "nosniff"
    assert health.headers.get("x-frame-options") == "DENY"
    assert "default-src 'self'" in (health.headers.get("content-security-policy") or "")

    metrics = await client.get("/metrics")
    assert metrics.status_code == 200
    assert "hamtachat_chat_requests_total" in metrics.text

    a_headers = await login_user(client, "admin", "Admin@123456")
    await client.post(
        "/api/auth/change-password",
        json={"current_password": "Admin@123456", "new_password": "AdminChanged@123"},
        headers=a_headers,
    )

    # Create provider with secret API key -> verify response masks it
    p_resp = await client.post(
        "/api/admin/providers",
        json={
            "name": "Secured vLLM",
            "provider_type": "vllm",
            "base_url": "http://127.0.0.1:8000",
            "api_key": "super-secret-token-12345",
            "is_enabled": False,
        },
        headers=a_headers,
    )
    assert p_resp.status_code == 201
    provs = (await client.get("/api/admin/providers")).json()
    sec_prov = next(p for p in provs if p["name"] == "Secured vLLM")
    assert sec_prov["api_key_masked"] == "••••••••"
    assert "super-secret-token-12345" not in json.dumps(provs)

    # Reject disallowed file extension on upload
    bad_up = await client.post(
        "/api/rag/documents",
        files={"file": ("malware.exe", b"MZ...", "application/octet-stream")},
        headers=a_headers,
    )
    assert bad_up.status_code == 400

    # Create conversation + chat message + test MD / JSON / PDF exports + Share link
    s_resp = await client.post(
        "/api/chat/stream",
        json={"prompt": "Hello export test", "use_rag": False},
        headers=a_headers,
    )
    assert s_resp.status_code == 200
    conv_id = None
    for line in s_resp.text.splitlines():
        if line.startswith("data: "):
            d = json.loads(line[6:])
            if "conversation_id" in d:
                conv_id = d["conversation_id"]
                break
    assert conv_id is not None

    md_exp = await client.get(f"/api/conversations/{conv_id}/export?format=md")
    assert md_exp.status_code == 200 and "Hello export test" in md_exp.text

    json_exp = await client.get(f"/api/conversations/{conv_id}/export?format=json")
    assert json_exp.status_code == 200 and json_exp.json()["id"] == conv_id

    pdf_exp = await client.get(f"/api/conversations/{conv_id}/export?format=pdf")
    assert pdf_exp.status_code == 200 and pdf_exp.content.startswith(b"%PDF")

    # Share link read-only endpoint
    share = await client.post(f"/api/conversations/{conv_id}/share", headers=a_headers)
    token = share.json()["share_token"]
    pub_view = await client.get(f"/api/share/{token}")
    assert pub_view.status_code == 200 and len(pub_view.json()["messages"]) >= 2

    # Backup & Restore roundtrip
    bak_file = create_backup(data_dir)
    assert bak_file.is_file()
    restore_dir = data_dir.parent / "restored_data"
    restored_count = restore_backup(bak_file, restore_dir)
    assert restored_count >= 1
    assert (restore_dir / "db" / "hamtachat.db").is_file()
