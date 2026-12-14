from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.database import get_db
from app.backend.dependencies import get_current_user
from app.backend.models import MCPServer, Persona, PromptTemplate, User, UserMemory
from app.backend.providers.manager import provider_manager
from app.backend.schemas import MemoryCreate, MemoryUpdate, PromptTemplateCreate, ToolTestRequest
from app.backend.tools.builtin import BUILTIN_TOOLS_SCHEMA, execute_builtin_tool
from app.backend.tools.mcp_client import call_mcp_tool
from app.backend.voice.engine import get_voice_status, synthesize_speech_bytes, transcribe_audio_bytes

router = APIRouter(tags=["extras"])


@router.get("/api/models")
async def list_available_models(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    models = await provider_manager.list_all_models(db)
    allowed = set(user.role.allowed_models_json or [])
    if allowed and not user.role.is_admin:
        models = [m for m in models if m["model"] in allowed]
    return models


@router.get("/api/personas")
async def list_personas(
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(Persona).order_by(Persona.id.asc()))
    return [
        {
            "id": p.id,
            "name": p.name,
            "slug": p.slug,
            "description": p.description,
            "system_prompt": p.system_prompt,
            "category": p.category,
            "default_params": p.default_params_json,
            "icon": p.icon,
            "is_builtin": p.is_builtin,
        }
        for p in res.scalars().all()
    ]


# ---------------- Prompt Library ----------------
@router.get("/api/prompts")
async def list_prompts(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(
        select(PromptTemplate)
        .where((PromptTemplate.user_id == user.id) | (PromptTemplate.is_shared.is_(True)))
        .order_by(PromptTemplate.id.desc())
    )
    return [
        {
            "id": p.id,
            "title": p.title,
            "category": p.category,
            "content": p.content,
            "variables": p.variables_json,
            "is_shared": p.is_shared,
            "mine": p.user_id == user.id,
        }
        for p in res.scalars().all()
    ]


@router.post("/api/prompts", status_code=status.HTTP_201_CREATED)
async def create_prompt(
    body: PromptTemplateCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    p = PromptTemplate(
        user_id=user.id,
        title=body.title,
        category=body.category,
        content=body.content,
        variables_json=body.variables_json,
        is_shared=bool(body.is_shared and user.role.is_admin),
    )
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return {"id": p.id, "title": p.title, "category": p.category, "content": p.content, "is_shared": p.is_shared}


@router.delete("/api/prompts/{prompt_id}")
async def delete_prompt(
    prompt_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(PromptTemplate).where(PromptTemplate.id == prompt_id))
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prompt not found")
    if p.user_id != user.id and not user.role.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not permitted")
    await db.delete(p)
    await db.commit()
    return {"ok": True}


# ---------------- User Long-term Memory ----------------
@router.get("/api/memories")
async def list_memories(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(UserMemory).where(UserMemory.user_id == user.id).order_by(UserMemory.id.desc()))
    return [
        {"id": m.id, "content": m.content, "category": m.category, "is_active": m.is_active}
        for m in res.scalars().all()
    ]


@router.post("/api/memories", status_code=status.HTTP_201_CREATED)
async def create_memory(
    body: MemoryCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    m = UserMemory(user_id=user.id, content=body.content, category=body.category, is_active=True)
    db.add(m)
    await db.commit()
    await db.refresh(m)
    return {"id": m.id, "content": m.content, "category": m.category, "is_active": m.is_active}


@router.patch("/api/memories/{memory_id}")
async def update_memory(
    memory_id: int,
    body: MemoryUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(UserMemory).where(UserMemory.id == memory_id, UserMemory.user_id == user.id))
    m = res.scalar_one_or_none()
    if m is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    if body.content is not None:
        m.content = body.content
    if body.is_active is not None:
        m.is_active = body.is_active
    await db.commit()
    return {"id": m.id, "content": m.content, "category": m.category, "is_active": m.is_active}


@router.delete("/api/memories/{memory_id}")
async def delete_memory(
    memory_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(UserMemory).where(UserMemory.id == memory_id, UserMemory.user_id == user.id))
    m = res.scalar_one_or_none()
    if m is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Memory not found")
    await db.delete(m)
    await db.commit()
    return {"ok": True}


# ---------------- Built-in Tools & MCP ----------------
@router.get("/api/tools")
async def list_tools(
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    mcp_res = await db.execute(select(MCPServer).where(MCPServer.is_enabled.is_(True)))
    mcp_tools = [
        {"server": s.name, "tools": s.tools_cache_json} for s in mcp_res.scalars().all()
    ]
    return {"builtin": BUILTIN_TOOLS_SCHEMA, "mcp": mcp_tools}


@router.post("/api/tools/test")
async def test_tool(
    body: ToolTestRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not user.role.can_use_tools and not user.role.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tools disabled for your role")
    try:
        if body.name.startswith("mcp:"):
            _, srv_name, tool_name = body.name.split(":", 2)
            s_res = await db.execute(select(MCPServer).where(MCPServer.name == srv_name))
            srv = s_res.scalar_one_or_none()
            if srv is None:
                raise ValueError("MCP server not found")
            return await call_mcp_tool(srv, tool_name, body.arguments)
        return await execute_builtin_tool(body.name, body.arguments, db=db, user_id=user.id)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


# ---------------- Offline Voice (faster-whisper + Piper) ----------------
@router.get("/api/voice/status")
async def voice_status(_user: User = Depends(get_current_user)) -> dict[str, Any]:
    return get_voice_status()


@router.post("/api/voice/stt")
async def voice_stt(
    file: UploadFile = File(...),
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    raw = await file.read()
    try:
        return transcribe_audio_bytes(raw)
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc


class TTSRequest(BaseModel):
    text: str


@router.post("/api/voice/tts")
async def voice_tts(
    body: TTSRequest,
    _user: User = Depends(get_current_user),
) -> Response:
    try:
        wav = synthesize_speech_bytes(body.text)
        return Response(content=wav, media_type="audio/wav")
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
