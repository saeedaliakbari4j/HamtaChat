from __future__ import annotations

import io
import zipfile

import pytest

from tests.conftest import login_user, register_and_login


@pytest.mark.asyncio
async def test_rag_rbac_and_hybrid_search(test_app):
    client, _ = test_app
    # Default role cannot upload RAG documents
    def_headers = await register_and_login(client, "basic_user")
    deny = await client.post(
        "/api/rag/documents",
        files={"file": ("notes.txt", b"HamtaChat offline RAG test", "text/plain")},
        headers=def_headers,
    )
    assert deny.status_code == 403
    await client.post("/api/auth/logout", headers=def_headers)

    # Admin can upload and search
    a_headers = await login_user(client, "admin", "Admin@123456")
    await client.post(
        "/api/auth/change-password",
        json={"current_password": "Admin@123456", "new_password": "AdminChanged@123"},
        headers=a_headers,
    )

    doc_content = (
        "# راهنمای همتاچت\n\n"
        "همتاچت یک پلتفرم هوش مصنوعی کاملاً آفلاین است که از Ollama و vLLM پشتیبانی می‌کند.\n\n"
        "The hybrid search engine combines Okapi BM25 and vector cosine similarity with RRF."
    ).encode()

    up = await client.post(
        "/api/rag/documents",
        files={"file": ("guide.md", doc_content, "text/markdown")},
        headers=a_headers,
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["id"]
    assert up.json()["chunk_count"] >= 1

    search = await client.post(
        "/api/rag/search",
        json={"query": "Okapi BM25 Ollama", "top_k": 3},
        headers=a_headers,
    )
    assert search.status_code == 200
    hits = search.json()["results"]
    assert len(hits) >= 1
    assert hits[0]["document_id"] == doc_id


@pytest.mark.asyncio
async def test_air_gapped_knowledge_pack_export_import_and_tamper_rejection(test_app):
    client, _ = test_app
    a_headers = await login_user(client, "admin", "Admin@123456")
    await client.post(
        "/api/auth/change-password",
        json={"current_password": "Admin@123456", "new_password": "AdminChanged@123"},
        headers=a_headers,
    )

    up = await client.post(
        "/api/rag/documents",
        files={"file": ("policy.txt", b"Air-gapped systems use signed knowledge packs.", "text/plain")},
        headers=a_headers,
    )
    doc_id = up.json()["id"]

    exp = await client.post(
        "/api/rag/packs/export",
        json={"pack_name": "security-pack", "document_ids": [doc_id]},
        headers=a_headers,
    )
    assert exp.status_code == 200
    pack_bytes = exp.content

    # Delete original doc, then import pack
    await client.delete(f"/api/rag/documents/{doc_id}", headers=a_headers)
    imp = await client.post(
        "/api/rag/packs/import",
        files={"file": ("security-pack.hpack", pack_bytes, "application/octet-stream")},
        headers=a_headers,
    )
    assert imp.status_code == 200
    assert imp.json()["imported_documents"] == 1
    assert imp.json()["imported_chunks"] >= 1

    # Tamper with bundle.json inside zip -> must be rejected
    tampered_buf = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(pack_bytes), "r") as zin, zipfile.ZipFile(tampered_buf, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "bundle.json":
                data = data.replace(b"Air-gapped", b"Tampered!!")
            zout.writestr(item, data)

    bad_imp = await client.post(
        "/api/rag/packs/import",
        files={"file": ("tampered.hpack", tampered_buf.getvalue(), "application/octet-stream")},
        headers=a_headers,
    )
    assert bad_imp.status_code == 400
    assert "checksum" in bad_imp.json()["detail"].lower() or "signature" in bad_imp.json()["detail"].lower()
