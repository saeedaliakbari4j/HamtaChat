from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.api.chat import get_branch_messages
from app.backend.database import get_db
from app.backend.dependencies import get_current_user
from app.backend.models import Conversation, Folder, Message, User
from app.backend.providers.base import ChatMessageInput, ChatRequest, GenerationParams
from app.backend.providers.manager import provider_manager
from app.backend.schemas import (
    ConversationCreate,
    ConversationUpdate,
    FolderCreate,
    ForkRequest,
    MergeBranchRequest,
    MessageEditRequest,
    ReplayRequest,
    SwitchBranchRequest,
)
from app.backend.services.export import export_json, export_markdown, export_pdf

router = APIRouter(tags=["conversations"])


def _serialize_message(m: Message) -> dict[str, Any]:
    return {
        "id": m.id,
        "conversation_id": m.conversation_id,
        "parent_id": m.parent_id,
        "branch_name": m.branch_name,
        "role": m.role,
        "content": m.content,
        "thinking_content": m.thinking_content,
        "citations": m.citations_json,
        "evidence": m.evidence_json,
        "timeline": m.timeline_json,
        "router_meta": m.router_meta_json,
        "model_used": m.model_used,
        "provider_used": m.provider_used,
        "tokens_in": m.tokens_in,
        "tokens_out": m.tokens_out,
        "latency_ms": m.latency_ms,
        "credits_charged": m.credits_charged,
        "created_at": m.created_at.isoformat(),
    }


def _serialize_conv(c: Conversation) -> dict[str, Any]:
    return {
        "id": c.id,
        "folder_id": c.folder_id,
        "title": c.title,
        "is_pinned": c.is_pinned,
        "share_token": c.share_token,
        "active_leaf_message_id": c.active_leaf_message_id,
        "persona_id": c.persona_id,
        "model_override": c.model_override,
        "router_enabled": c.router_enabled,
        "created_at": c.created_at.isoformat(),
        "updated_at": c.updated_at.isoformat(),
    }


@router.get("/api/folders")
async def list_folders(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(Folder).where(Folder.user_id == user.id).order_by(Folder.name))
    return [{"id": f.id, "name": f.name, "color": f.color} for f in res.scalars().all()]


@router.post("/api/folders", status_code=status.HTTP_201_CREATED)
async def create_folder(
    body: FolderCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    f = Folder(user_id=user.id, name=body.name.strip(), color=body.color)
    db.add(f)
    await db.commit()
    await db.refresh(f)
    return {"id": f.id, "name": f.name, "color": f.color}


@router.delete("/api/folders/{folder_id}")
async def delete_folder(
    folder_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Folder).where(Folder.id == folder_id, Folder.user_id == user.id))
    f = res.scalar_one_or_none()
    if f is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Folder not found")
    await db.delete(f)
    await db.commit()
    return {"ok": True}


@router.get("/api/conversations")
async def list_conversations(
    folder_id: int | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(Conversation).where(Conversation.user_id == user.id)
    if folder_id is not None:
        stmt = stmt.where(Conversation.folder_id == folder_id)
    stmt = stmt.order_by(Conversation.is_pinned.desc(), Conversation.updated_at.desc())
    res = await db.execute(stmt)
    return [_serialize_conv(c) for c in res.scalars().all()]


@router.post("/api/conversations", status_code=status.HTTP_201_CREATED)
async def create_conversation(
    body: ConversationCreate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    conv = Conversation(
        user_id=user.id,
        title=body.title,
        folder_id=body.folder_id,
        persona_id=body.persona_id,
        model_override=body.model_override,
        router_enabled=body.router_enabled,
    )
    db.add(conv)
    await db.commit()
    await db.refresh(conv)
    return _serialize_conv(conv)


@router.get("/api/conversations/search")
async def search_conversations(
    q: str = Query(min_length=1, max_length=200),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    needle = f"%{q.strip()}%"
    c_res = await db.execute(
        select(Conversation)
        .where(Conversation.user_id == user.id, Conversation.title.ilike(needle))
        .order_by(Conversation.updated_at.desc())
    )
    hits_by_id: dict[int, dict[str, Any]] = {
        c.id: {**_serialize_conv(c), "match_snippet": c.title} for c in c_res.scalars().all()
    }
    m_res = await db.execute(
        select(Message, Conversation)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(Conversation.user_id == user.id, Message.content.ilike(needle))
        .order_by(Message.id.desc())
        .limit(40)
    )
    for msg, conv in m_res.all():
        if conv.id not in hits_by_id:
            hits_by_id[conv.id] = {**_serialize_conv(conv), "match_snippet": msg.content[:140]}
    return list(hits_by_id.values())


@router.get("/api/conversations/{conv_id}")
async def get_conversation(
    conv_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    msgs = await get_branch_messages(db, conv)
    return {
        "conversation": _serialize_conv(conv),
        "messages": [_serialize_message(m) for m in msgs],
    }


@router.patch("/api/conversations/{conv_id}")
async def update_conversation(
    conv_id: int,
    body: ConversationUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    if body.title is not None:
        conv.title = body.title
    if body.folder_id is not None:
        conv.folder_id = body.folder_id
    if body.is_pinned is not None:
        conv.is_pinned = body.is_pinned
    if body.persona_id is not None:
        conv.persona_id = body.persona_id
    if body.model_override is not None:
        conv.model_override = body.model_override
    if body.router_enabled is not None:
        conv.router_enabled = body.router_enabled
    await db.commit()
    await db.refresh(conv)
    return _serialize_conv(conv)


@router.delete("/api/conversations/{conv_id}")
async def delete_conversation(
    conv_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    await db.delete(conv)
    await db.commit()
    return {"ok": True}


@router.patch("/api/messages/{message_id}")
async def edit_message(
    message_id: int,
    body: MessageEditRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(
        select(Message, Conversation)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .where(Message.id == message_id, Conversation.user_id == user.id)
    )
    row = res.first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found")
    msg, _ = row
    msg.content = body.content
    await db.commit()
    return _serialize_message(msg)


@router.post("/api/conversations/{conv_id}/share")
async def create_share_link(
    conv_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    if not conv.share_token:
        conv.share_token = secrets.token_urlsafe(16)
        await db.commit()
    return {"share_token": conv.share_token}


@router.delete("/api/conversations/{conv_id}/share")
async def revoke_share_link(
    conv_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    conv.share_token = None
    await db.commit()
    return {"ok": True}


@router.get("/api/share/{token}")
async def view_shared_conversation(
    token: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.share_token == token))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shared conversation not found")
    msgs = await get_branch_messages(db, conv)
    return {
        "title": conv.title,
        "created_at": conv.created_at.isoformat(),
        "messages": [_serialize_message(m) for m in msgs],
    }


@router.get("/api/conversations/{conv_id}/export")
async def export_conversation(
    conv_id: int,
    format: str = Query(default="md", pattern="^(md|json|pdf)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    msgs = await get_branch_messages(db, conv)

    if format == "md":
        content = export_markdown(conv, msgs)
        return Response(
            content=content.encode("utf-8"),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="conversation-{conv.id}.md"'},
        )
    if format == "json":
        content = export_json(conv, msgs)
        return Response(
            content=content.encode("utf-8"),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="conversation-{conv.id}.json"'},
        )
    pdf_bytes = export_pdf(conv, msgs)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="conversation-{conv.id}.pdf"'},
    )


# ---------------- Feature #1: Conversation Git ----------------
@router.get("/api/conversations/{conv_id}/tree")
async def get_conversation_tree(
    conv_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    m_res = await db.execute(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.id.asc())
    )
    all_msgs = list(m_res.scalars().all())
    parent_ids = {m.parent_id for m in all_msgs if m.parent_id is not None}
    leaves = [
        {"leaf_message_id": m.id, "branch_name": m.branch_name, "preview": m.content[:80], "role": m.role}
        for m in all_msgs
        if m.id not in parent_ids
    ]
    return {
        "conversation_id": conv.id,
        "active_leaf_message_id": conv.active_leaf_message_id,
        "nodes": [_serialize_message(m) for m in all_msgs],
        "branches": leaves,
    }


@router.post("/api/conversations/{conv_id}/fork")
async def fork_conversation(
    conv_id: int,
    body: ForkRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    m_res = await db.execute(
        select(Message).where(Message.id == body.message_id, Message.conversation_id == conv.id)
    )
    anchor = m_res.scalar_one_or_none()
    if anchor is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Anchor message not found")

    fork_marker = Message(
        conversation_id=conv.id,
        parent_id=anchor.id,
        branch_name=body.branch_name.strip(),
        role="system",
        content=f"Branched into '{body.branch_name.strip()}' from message #{anchor.id}",
    )
    db.add(fork_marker)
    await db.flush()
    conv.active_leaf_message_id = fork_marker.id
    await db.commit()
    await db.refresh(fork_marker)
    return {"fork_node": _serialize_message(fork_marker), "active_leaf_message_id": conv.active_leaf_message_id}


@router.post("/api/conversations/{conv_id}/switch-branch")
async def switch_branch(
    conv_id: int,
    body: SwitchBranchRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    m_res = await db.execute(
        select(Message).where(Message.id == body.leaf_message_id, Message.conversation_id == conv.id)
    )
    if m_res.scalar_one_or_none() is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Leaf message not found")
    conv.active_leaf_message_id = body.leaf_message_id
    await db.commit()
    msgs = await get_branch_messages(db, conv, leaf_id=body.leaf_message_id)
    return {"active_leaf_message_id": conv.active_leaf_message_id, "messages": [_serialize_message(m) for m in msgs]}


@router.get("/api/conversations/{conv_id}/diff")
async def diff_branches(
    conv_id: int,
    left_leaf_id: int,
    right_leaf_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    left = await get_branch_messages(db, conv, leaf_id=left_leaf_id)
    right = await get_branch_messages(db, conv, leaf_id=right_leaf_id)
    left_ids = {m.id for m in left}
    right_ids = {m.id for m in right}
    common = [m for m in left if m.id in right_ids]
    left_only = [m for m in left if m.id not in right_ids]
    right_only = [m for m in right if m.id not in left_ids]
    return {
        "common_ancestor_count": len(common),
        "common": [_serialize_message(m) for m in common],
        "left_only": [_serialize_message(m) for m in left_only],
        "right_only": [_serialize_message(m) for m in right_only],
    }


@router.post("/api/conversations/{conv_id}/merge")
async def merge_branches(
    conv_id: int,
    body: MergeBranchRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    source_msgs = await get_branch_messages(db, conv, leaf_id=body.source_leaf_id)
    target_msgs = await get_branch_messages(db, conv, leaf_id=body.target_leaf_id)
    target_ids = {m.id for m in target_msgs}
    new_from_source = [m for m in source_msgs if m.id not in target_ids and m.role != "system"]
    summary = body.summary_note or "\n\n".join(f"[{m.role}]: {m.content[:280]}" for m in new_from_source)
    merge_msg = Message(
        conversation_id=conv.id,
        parent_id=body.target_leaf_id,
        branch_name=target_msgs[-1].branch_name if target_msgs else "main",
        role="assistant",
        content=f"**Merged Branch Summary (from leaf #{body.source_leaf_id}):**\n\n{summary}",
        model_used="conversation-git-merge",
    )
    db.add(merge_msg)
    await db.flush()
    conv.active_leaf_message_id = merge_msg.id
    await db.commit()
    await db.refresh(merge_msg)
    return {"merged_message": _serialize_message(merge_msg)}


# ---------------- Feature #8: Time-Travel & Replay ----------------
@router.post("/api/conversations/{conv_id}/replay")
async def replay_conversation(
    conv_id: int,
    body: ReplayRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id))
    conv = res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    msgs = await get_branch_messages(db, conv, leaf_id=body.leaf_message_id)
    user_turns = [m for m in msgs if m.role == "user"]
    if not user_turns:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No user turns to replay")

    live_cfg = await provider_manager.get_live_llm_settings(db)
    params = GenerationParams(
        temperature=float(body.temperature if body.temperature is not None else live_cfg.get("temperature", 0.7)),
        max_tokens=int(live_cfg.get("max_tokens", 1024)),
    )

    replayed_turns: list[dict[str, Any]] = []
    history_ctx: list[ChatMessageInput] = [
        ChatMessageInput(role="system", content=str(live_cfg.get("global_system_prompt", "")))
    ]
    for idx, ut in enumerate(user_turns):
        history_ctx.append(ChatMessageInput(role="user", content=ut.content))
        req = ChatRequest(model=body.target_model, messages=list(history_ctx), params=params)
        parts: list[str] = []
        async for ev in provider_manager.stream_with_fallback(
            db, req, preferred_provider=body.target_provider, user_id=user.id
        ):
            if ev.type == "content":
                parts.append(ev.text)
        replay_answer = "".join(parts)
        history_ctx.append(ChatMessageInput(role="assistant", content=replay_answer))

        # Find original assistant reply following this user turn
        orig_answer = ""
        for m in msgs:
            if m.parent_id == ut.id and m.role == "assistant":
                orig_answer = m.content
                break

        replayed_turns.append(
            {
                "turn": idx + 1,
                "prompt": ut.content,
                "original_response": orig_answer,
                "replayed_response": replay_answer,
                "target_model": body.target_model,
            }
        )

    return {
        "conversation_id": conv.id,
        "target_model": body.target_model,
        "turns": replayed_turns,
    }
