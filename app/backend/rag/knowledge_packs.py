from __future__ import annotations

import hashlib
import hmac
import io
import json
import zipfile
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.config import get_settings
from app.backend.models import Document, DocumentChunk, PromptTemplate
from app.backend.rag.store import VectorStore, index_document_chunks


def _pack_signing_key() -> bytes:
    return hashlib.sha256(f"hpack:{get_settings().resolved_secret_key}".encode()).digest()


def _sign_payload(payload_bytes: bytes) -> str:
    return hmac.new(_pack_signing_key(), payload_bytes, hashlib.sha256).hexdigest()


async def export_knowledge_pack(
    db: AsyncSession,
    user_id: int,
    pack_name: str,
    document_ids: list[int],
    include_shared_prompts: bool = True,
) -> tuple[str, bytes]:
    """Bundle documents, chunks, precomputed vectors, and prompts into a signed .hpack ZIP."""
    docs_res = await db.execute(
        select(Document).where(
            Document.id.in_(document_ids),
            (Document.user_id == user_id) | (Document.is_shared.is_(True)),
        )
    )
    docs = list(docs_res.scalars().all())
    if not docs:
        raise ValueError("No accessible documents found for export")

    store = VectorStore()
    docs_payload: list[dict[str, Any]] = []
    for doc in docs:
        ch_res = await db.execute(
            select(DocumentChunk).where(DocumentChunk.document_id == doc.id).order_by(DocumentChunk.chunk_index)
        )
        chunks = list(ch_res.scalars().all())
        vecs = store.get_vectors_for_chunks([c.id for c in chunks])
        docs_payload.append(
            {
                "filename": doc.filename_original,
                "mime_type": doc.mime_type,
                "file_size": doc.file_size,
                "is_shared": doc.is_shared,
                "chunks": [
                    {
                        "chunk_index": c.chunk_index,
                        "content": c.content,
                        "page_number": c.page_number,
                        "section_title": c.section_title,
                        "token_count": c.token_count,
                        "vector": vecs[c.id].tolist() if c.id in vecs else [],
                    }
                    for c in chunks
                ],
            }
        )

    prompts_payload: list[dict[str, Any]] = []
    if include_shared_prompts:
        pr_res = await db.execute(
            select(PromptTemplate).where(
                (PromptTemplate.user_id == user_id) | (PromptTemplate.is_shared.is_(True))
            )
        )
        for p in pr_res.scalars().all():
            prompts_payload.append(
                {
                    "title": p.title,
                    "category": p.category,
                    "content": p.content,
                    "variables_json": p.variables_json,
                }
            )

    bundle_data = {
        "format": "hamtachat-knowledge-pack-v1",
        "pack_name": pack_name,
        "exported_at": datetime.now(UTC).isoformat(),
        "documents": docs_payload,
        "prompts": prompts_payload,
    }
    data_bytes = json.dumps(bundle_data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    data_sha256 = hashlib.sha256(data_bytes).hexdigest()
    manifest = {
        "pack_name": pack_name,
        "data_sha256": data_sha256,
        "hmac_sha256": _sign_payload(data_bytes),
        "doc_count": len(docs_payload),
        "prompt_count": len(prompts_payload),
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bundle.json", data_bytes)
        zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"))

    safe_name = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in pack_name).strip("_") or "pack"
    filename = f"{safe_name}.hpack"
    return filename, buf.getvalue()


async def import_knowledge_pack(
    db: AsyncSession,
    user_id: int,
    raw_bytes: bytes,
    make_shared: bool = False,
) -> dict[str, Any]:
    """Verify HMAC signature and SHA-256 checksum of .hpack archive, then import without re-embedding."""
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        names = set(zf.namelist())
        for name in names:
            if ".." in name or name.startswith("/") or name.startswith("\\"):
                raise ValueError("Unsafe path detected inside knowledge pack")
        if "manifest.json" not in names or "bundle.json" not in names:
            raise ValueError("Invalid knowledge pack: missing manifest.json or bundle.json")

        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        data_bytes = zf.read("bundle.json")

    actual_sha = hashlib.sha256(data_bytes).hexdigest()
    if not hmac.compare_digest(actual_sha, str(manifest.get("data_sha256", ""))):
        raise ValueError("Knowledge pack checksum mismatch (corrupted or tampered)")

    expected_sig = _sign_payload(data_bytes)
    if not hmac.compare_digest(expected_sig, str(manifest.get("hmac_sha256", ""))):
        raise ValueError("Knowledge pack signature invalid (tampered or untrusted key)")

    bundle = json.loads(data_bytes.decode("utf-8"))
    pack_id = bundle.get("pack_name", "imported-pack")
    imported_docs = 0
    imported_chunks = 0
    imported_prompts = 0

    for doc_entry in bundle.get("documents", []):
        doc = Document(
            user_id=user_id,
            filename_original=str(doc_entry["filename"])[:250],
            stored_path=f"hpack://{pack_id}/{doc_entry['filename']}",
            mime_type=str(doc_entry.get("mime_type", "text/plain")),
            file_size=int(doc_entry.get("file_size", 0)),
            chunk_count=len(doc_entry.get("chunks", [])),
            pack_id=pack_id,
            is_shared=make_shared or bool(doc_entry.get("is_shared", False)),
        )
        db.add(doc)
        await db.flush()

        chunk_objs: list[DocumentChunk] = []
        vecs: list[list[float]] = []
        for ch in doc_entry.get("chunks", []):
            c_obj = DocumentChunk(
                document_id=doc.id,
                chunk_index=int(ch["chunk_index"]),
                content=str(ch["content"]),
                page_number=ch.get("page_number"),
                section_title=ch.get("section_title"),
                token_count=int(ch.get("token_count", 0)),
            )
            db.add(c_obj)
            chunk_objs.append(c_obj)
            vecs.append(ch.get("vector") or [])
        await db.flush()

        has_all_vecs = all(len(v) > 0 for v in vecs)
        await index_document_chunks(
            db, doc, chunk_objs, precomputed_vectors=vecs if has_all_vecs else None
        )
        imported_docs += 1
        imported_chunks += len(chunk_objs)

    for pr in bundle.get("prompts", []):
        db.add(
            PromptTemplate(
                user_id=user_id,
                title=str(pr["title"])[:200],
                category=str(pr.get("category", "general"))[:64],
                content=str(pr["content"]),
                variables_json=list(pr.get("variables_json", [])),
                is_shared=make_shared,
            )
        )
        imported_prompts += 1

    await db.commit()
    return {
        "pack_name": pack_id,
        "imported_documents": imported_docs,
        "imported_chunks": imported_chunks,
        "imported_prompts": imported_prompts,
    }
