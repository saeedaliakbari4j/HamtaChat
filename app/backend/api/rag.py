from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.config import get_settings
from app.backend.database import get_db
from app.backend.dependencies import get_current_user
from app.backend.models import AuditLog, Document, DocumentChunk, User
from app.backend.rag.knowledge_packs import export_knowledge_pack, import_knowledge_pack
from app.backend.rag.parser import extract_pages_from_bytes, smart_chunk_pages
from app.backend.rag.store import VectorStore, hybrid_search, index_document_chunks
from app.backend.schemas import PackExportRequest, RagSearchRequest

router = APIRouter(prefix="/api/rag", tags=["rag"])

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md", ".markdown", ".csv", ".json"}


@router.get("/documents")
async def list_documents(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(
        select(Document)
        .where((Document.user_id == user.id) | (Document.is_shared.is_(True)))
        .order_by(Document.created_at.desc())
    )
    return [
        {
            "id": d.id,
            "filename": d.filename_original,
            "mime_type": d.mime_type,
            "file_size": d.file_size,
            "chunk_count": d.chunk_count,
            "pack_id": d.pack_id,
            "is_shared": d.is_shared,
            "created_at": d.created_at.isoformat(),
        }
        for d in res.scalars().all()
    ]


@router.post("/documents", status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile = File(...),
    is_shared: bool = Form(default=False),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not user.role.can_upload_rag and not user.role.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your role does not permit uploading RAG documents",
        )

    settings = get_settings()
    safe_orig = Path(file.filename or "document.txt").name
    ext = Path(safe_orig).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext}'. Allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )

    raw = await file.read()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit",
        )
    if not raw:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty")

    try:
        pages = extract_pages_from_bytes(safe_orig, raw)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Parse failed: {exc}") from exc

    parsed_chunks = smart_chunk_pages(pages)
    if not parsed_chunks:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No extractable text found in document")

    stored_name = f"{uuid.uuid4().hex}_{safe_orig}"
    stored_path = settings.uploads_dir / stored_name
    stored_path.write_bytes(raw)

    doc = Document(
        user_id=user.id,
        filename_original=safe_orig,
        stored_path=str(stored_path),
        mime_type=file.content_type or "application/octet-stream",
        file_size=len(raw),
        chunk_count=len(parsed_chunks),
        is_shared=bool(is_shared and user.role.is_admin),
    )
    db.add(doc)
    await db.flush()

    chunk_objs: list[DocumentChunk] = []
    for ch in parsed_chunks:
        c_obj = DocumentChunk(
            document_id=doc.id,
            chunk_index=ch.chunk_index,
            content=ch.content,
            page_number=ch.page_number,
            section_title=ch.section_title,
            token_count=ch.token_count,
        )
        db.add(c_obj)
        chunk_objs.append(c_obj)
    await db.flush()

    await index_document_chunks(db, doc, chunk_objs)
    db.add(
        AuditLog(
            actor_user_id=user.id,
            action="rag.upload",
            target_type="document",
            target_id=str(doc.id),
            details_json={"filename": safe_orig, "chunks": len(chunk_objs)},
        )
    )
    await db.commit()
    return {
        "id": doc.id,
        "filename": doc.filename_original,
        "chunk_count": doc.chunk_count,
        "file_size": doc.file_size,
        "is_shared": doc.is_shared,
    }


@router.delete("/documents/{doc_id}")
async def delete_document(
    doc_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Document).where(Document.id == doc_id))
    doc = res.scalar_one_or_none()
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if doc.user_id != user.id and not user.role.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted")

    VectorStore().delete_document_vectors(doc.id)
    if doc.stored_path and not doc.stored_path.startswith("hpack://"):
        Path(doc.stored_path).unlink(missing_ok=True)
    await db.delete(doc)
    await db.commit()
    return {"ok": True}


@router.post("/search")
async def search_rag(
    body: RagSearchRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    hits = await hybrid_search(db, query=body.query, user_id=user.id, top_k=body.top_k, doc_ids=body.doc_ids)
    return {"query": body.query, "results": hits}


@router.post("/packs/export")
async def export_pack(
    body: PackExportRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    try:
        filename, payload = await export_knowledge_pack(
            db,
            user_id=user.id,
            pack_name=body.pack_name,
            document_ids=body.document_ids,
            include_shared_prompts=body.include_shared_prompts,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return Response(
        content=payload,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/packs/import")
async def import_pack(
    file: UploadFile = File(...),
    make_shared: bool = Form(default=False),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not user.role.can_upload_rag and not user.role.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="RAG upload permission required")
    raw = await file.read()
    try:
        return await import_knowledge_pack(
            db,
            user_id=user.id,
            raw_bytes=raw,
            make_shared=bool(make_shared and user.role.is_admin),
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
