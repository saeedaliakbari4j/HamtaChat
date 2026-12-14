from __future__ import annotations

import json
import secrets
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.database import get_db
from app.backend.dependencies import get_current_user
from app.backend.models import Conversation, Message, User, UserMemory
from app.backend.providers.base import ChatMessageInput, ChatRequest, GenerationParams
from app.backend.providers.manager import provider_manager
from app.backend.rag.store import hybrid_search
from app.backend.schemas import (
    ChatStreamRequest,
    ContextBudgetRequest,
    RegenerateTimelineRequest,
    SelfConsistencyRequest,
)
from app.backend.services.context_budget import compress_history_extractive, compute_context_budget
from app.backend.services.evidence import analyze_evidence, compute_self_consistency
from app.backend.services.quota import estimate_prompt_credits, finalize_or_refund_quota, reserve_quota_atomic
from app.backend.services.router import route_request
from app.backend.tools.builtin import BUILTIN_TOOLS_SCHEMA, execute_builtin_tool

router = APIRouter(prefix="/api/chat", tags=["chat"])


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def get_branch_messages(db: AsyncSession, conv: Conversation, leaf_id: int | None = None) -> list[Message]:
    res = await db.execute(
        select(Message).where(Message.conversation_id == conv.id).order_by(Message.id.asc())
    )
    all_msgs = list(res.scalars().all())
    if not all_msgs:
        return []
    by_id = {m.id: m for m in all_msgs}
    cur_id = leaf_id or conv.active_leaf_message_id or all_msgs[-1].id
    chain: list[Message] = []
    seen: set[int] = set()
    while cur_id and cur_id in by_id and cur_id not in seen:
        seen.add(cur_id)
        m = by_id[cur_id]
        chain.append(m)
        cur_id = m.parent_id or 0
    chain.reverse()
    return chain


@router.post("/stream")
async def stream_chat(
    body: ChatStreamRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> StreamingResponse:
    live_cfg = await provider_manager.get_live_llm_settings(db)
    available_models = await provider_manager.list_all_models(db)

    # Conversation resolution
    if body.conversation_id is not None:
        c_res = await db.execute(
            select(Conversation).where(Conversation.id == body.conversation_id, Conversation.user_id == user.id)
        )
        conv = c_res.scalar_one_or_none()
        if conv is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    else:
        conv = Conversation(
            user_id=user.id,
            title=body.prompt.strip()[:60] or "گفتگوی جدید",
            persona_id=body.persona_id,
            model_override=body.model_override,
            router_enabled=body.router_enabled,
        )
        db.add(conv)
        await db.commit()
        await db.refresh(conv)

    history_msgs = await get_branch_messages(db, conv, leaf_id=body.parent_message_id)
    excluded_hist = set(body.excluded_history_ids)
    filtered_history = [m for m in history_msgs if m.id not in excluded_hist]

    # RAG retrieval
    rag_chunks: list[dict[str, Any]] = []
    if body.use_rag:
        rag_chunks = await hybrid_search(
            db,
            query=body.prompt,
            user_id=user.id,
            top_k=5,
            doc_ids=body.rag_doc_ids,
            excluded_chunk_ids=set(body.excluded_chunk_ids),
        )

    # User memories
    memories_text = ""
    if user.memory_enabled:
        mem_res = await db.execute(
            select(UserMemory).where(UserMemory.user_id == user.id, UserMemory.is_active.is_(True))
        )
        mems = [m.content for m in mem_res.scalars().all()]
        if mems:
            memories_text = "User Preferences & Memories:\n" + "\n".join(f"- {m}" for m in mems)

    # Adaptive Persona Router
    route_meta = await route_request(
        db=db,
        prompt=body.prompt,
        role=user.role,
        available_models=available_models,
        default_model=str(live_cfg.get("default_model", "hamta-offline-pro")),
        has_images=bool(body.images),
        has_rag=bool(rag_chunks),
        override_model=body.model_override or conv.model_override,
        override_persona_id=body.persona_id or conv.persona_id,
        router_enabled=body.router_enabled and bool(live_cfg.get("adaptive_router_enabled", True)),
    )

    # Enforce role's allowed models if configured
    allowed = set(user.role.allowed_models_json or [])
    if allowed and route_meta["selected_model"] not in allowed:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Model not permitted for your role")

    # Estimate & atomically reserve Quota Economy
    est = estimate_prompt_credits(
        prompt=body.prompt,
        context_tokens=sum(len(m.content.split()) for m in filtered_history),
        has_images=bool(body.images),
        use_tools=body.use_tools and user.role.can_use_tools,
        use_rag=bool(rag_chunks),
        model_name=route_meta["selected_model"],
    )
    credits_cost = est["estimated_credits"]
    date_key, _ = await reserve_quota_atomic(db, user, credits_cost=credits_cost)

    # Save User message in Conversation Git tree
    parent_id = body.parent_message_id if body.parent_message_id is not None else conv.active_leaf_message_id
    branch_name = body.branch_name or (filtered_history[-1].branch_name if filtered_history else "main")
    user_msg = Message(
        conversation_id=conv.id,
        parent_id=parent_id,
        branch_name=branch_name,
        role="user",
        content=body.prompt,
        attachments_json=[{"type": "image", "size": len(img)} for img in body.images],
        credits_charged=credits_cost,
    )
    db.add(user_msg)
    await db.commit()
    await db.refresh(user_msg)

    # Build system prompt + RAG context
    sys_parts = [str(live_cfg.get("global_system_prompt", ""))]
    if route_meta.get("persona_system_prompt"):
        sys_parts.append(route_meta["persona_system_prompt"])
    if memories_text:
        sys_parts.append(memories_text)
    if rag_chunks:
        rag_block = "\n".join(
            f"[DOC:{c['filename']}#chunk={c['chunk_id']}] {c['content'][:500]}"
            for c in rag_chunks
        )
        sys_parts.append(f"Retrieved Knowledge Context:\n{rag_block}")
    full_system_prompt = "\n\n".join(p for p in sys_parts if p.strip())

    # Assemble LLM messages
    llm_messages: list[ChatMessageInput] = [ChatMessageInput(role="system", content=full_system_prompt)]
    for hm in filtered_history[-20:]:
        llm_messages.append(ChatMessageInput(role=hm.role, content=hm.content))
    llm_messages.append(ChatMessageInput(role="user", content=body.prompt, images=body.images))

    # Merge parameters with adaptive overrides
    overrides = route_meta.get("param_overrides") or {}
    params = GenerationParams(
        temperature=float(overrides.get("temperature", live_cfg.get("temperature", 0.7))),
        top_p=float(overrides.get("top_p", live_cfg.get("top_p", 0.9))),
        top_k=int(overrides.get("top_k", live_cfg.get("top_k", 40))),
        min_p=float(live_cfg.get("min_p", 0.05)),
        repeat_penalty=float(live_cfg.get("repeat_penalty", 1.1)),
        presence_penalty=float(live_cfg.get("presence_penalty", 0.0)),
        frequency_penalty=float(live_cfg.get("frequency_penalty", 0.0)),
        seed=live_cfg.get("seed"),
        stop=list(live_cfg.get("stop") or []),
        mirostat=int(live_cfg.get("mirostat", 0)),
        num_ctx=int(live_cfg.get("num_ctx", 8192)),
        max_tokens=int(live_cfg.get("max_tokens", 2048)),
        keep_alive=str(live_cfg.get("keep_alive", "10m")),
    )

    stream_id = secrets.token_urlsafe(12)
    cancel_ev = provider_manager.register_stream(stream_id)

    async def event_generator():
        timeline: list[dict[str, Any]] = []
        t_start = time.perf_counter()
        content_acc: list[str] = []
        thinking_acc: list[str] = []
        tokens_in = 0
        tokens_out = 0
        used_model = route_meta["selected_model"]
        used_provider = route_meta["selected_provider"] or live_cfg.get("default_provider")
        succeeded = False

        try:
            yield _sse(
                "meta",
                {
                    "stream_id": stream_id,
                    "conversation_id": conv.id,
                    "user_message_id": user_msg.id,
                    "router": route_meta,
                    "credits_charged": credits_cost,
                    "rag_chunks": [
                        {
                            "chunk_id": c["chunk_id"],
                            "document_id": c["document_id"],
                            "filename": c["filename"],
                            "page_number": c.get("page_number"),
                            "score": c.get("score"),
                            "excerpt": c["content"][:220],
                        }
                        for c in rag_chunks
                    ],
                },
            )

            # Timeline Step 1: Routing
            step_route = {
                "step": "router",
                "title": f"Adaptive Router -> {route_meta['category']} ({used_model})",
                "detail": route_meta["reason_fa"],
                "status": "done",
            }
            timeline.append(step_route)
            yield _sse("step", step_route)

            # Timeline Step 2: RAG retrieval
            if rag_chunks:
                step_rag = {
                    "step": "rag",
                    "title": f"Retrieved {len(rag_chunks)} evidence chunks",
                    "chunks": [
                        {"chunk_id": c["chunk_id"], "filename": c["filename"], "score": c["score"]}
                        for c in rag_chunks
                    ],
                    "status": "done",
                }
                timeline.append(step_rag)
                yield _sse("step", step_rag)

            # Timeline Step 3: Optional built-in tools pre-pass if requested
            if body.use_tools and user.role.can_use_tools:
                if any(ch.isdigit() for ch in body.prompt) and any(op in body.prompt for op in ("+", "-", "*", "/")):
                    import re

                    m_expr = re.search(r"(\d[\d\s\+\-\*/\.\(\)]{2,40}\d)", body.prompt)
                    if m_expr:
                        try:
                            calc_res = await execute_builtin_tool("calculator", {"expression": m_expr.group(1)})
                            step_tool = {"step": "tool", "tool": "calculator", "result": calc_res, "status": "done"}
                            timeline.append(step_tool)
                            yield _sse("step", step_tool)
                            llm_messages.append(
                                ChatMessageInput(role="system", content=f"Tool calculator result: {json.dumps(calc_res)}")
                            )
                        except Exception:
                            pass

            req = ChatRequest(
                model=used_model,
                messages=llm_messages,
                params=params,
                tools=BUILTIN_TOOLS_SCHEMA if (body.use_tools and user.role.can_use_tools) else None,
                json_schema=body.json_schema,
                cancel_event=cancel_ev,
            )

            async for ev in provider_manager.stream_with_fallback(
                db=db,
                request=req,
                preferred_provider=body.provider_override or route_meta.get("selected_provider"),
                allow_fallback=bool(live_cfg.get("auto_fallback", True)),
                user_id=user.id,
            ):
                if await request.is_disconnected():
                    cancel_ev.set()
                    break
                if ev.type == "thinking":
                    thinking_acc.append(ev.text)
                    yield _sse("thinking", {"text": ev.text})
                elif ev.type == "content":
                    content_acc.append(ev.text)
                    yield _sse("content", {"text": ev.text})
                elif ev.type == "fallback":
                    fb_step = {"step": "fallback", "title": ev.text, "status": "done"}
                    timeline.append(fb_step)
                    yield _sse("step", fb_step)
                elif ev.type == "tool_call" and ev.tool_call:
                    fn = ev.tool_call.get("function") or {}
                    t_name = fn.get("name", "")
                    raw_args = fn.get("arguments", "{}")
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                    try:
                        t_out = await execute_builtin_tool(t_name, args, db=db, user_id=user.id)
                    except Exception as tex:
                        t_out = {"error": str(tex)}
                    step_tc = {"step": "tool", "tool": t_name, "result": t_out, "status": "done"}
                    timeline.append(step_tc)
                    yield _sse("step", step_tc)
                elif ev.type == "done":
                    tokens_in = ev.tokens_in
                    tokens_out = ev.tokens_out
                    used_model = ev.model_name or used_model
                    used_provider = ev.provider_name or used_provider
                    succeeded = True
                elif ev.type == "error":
                    yield _sse("error", {"message": ev.error or "Generation failed"})
                    return

            full_content = "".join(content_acc)
            full_thinking = "".join(thinking_acc) or None
            if not full_content and not cancel_ev.is_set():
                full_content = "(No response text generated)"

            evidence = analyze_evidence(full_content, rag_chunks)
            latency_ms = int((time.perf_counter() - t_start) * 1000)

            asst_msg = Message(
                conversation_id=conv.id,
                parent_id=user_msg.id,
                branch_name=branch_name,
                role="assistant",
                content=full_content,
                thinking_content=full_thinking,
                citations_json=[
                    {
                        "chunk_id": c["chunk_id"],
                        "document_id": c["document_id"],
                        "filename": c["filename"],
                        "page_number": c.get("page_number"),
                        "excerpt": c["content"][:220],
                    }
                    for c in rag_chunks
                ],
                evidence_json=evidence,
                timeline_json=timeline,
                router_meta_json=route_meta,
                model_used=used_model,
                provider_used=used_provider,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                latency_ms=latency_ms,
            )
            db.add(asst_msg)
            await db.flush()
            conv.active_leaf_message_id = asst_msg.id
            await db.commit()
            await db.refresh(asst_msg)

            await finalize_or_refund_quota(
                db=db,
                user_id=user.id,
                date_key=date_key,
                credits_cost=credits_cost,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                success=succeeded or bool(content_acc),
            )

            yield _sse("evidence", evidence)
            yield _sse(
                "done",
                {
                    "assistant_message_id": asst_msg.id,
                    "conversation_id": conv.id,
                    "model_used": used_model,
                    "provider_used": used_provider,
                    "tokens_in": tokens_in,
                    "tokens_out": tokens_out,
                    "latency_ms": latency_ms,
                },
            )
        finally:
            provider_manager.unregister_stream(stream_id)
            if not succeeded and not content_acc:
                await finalize_or_refund_quota(
                    db=db,
                    user_id=user.id,
                    date_key=date_key,
                    credits_cost=credits_cost,
                    tokens_in=0,
                    tokens_out=0,
                    success=False,
                )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/cancel/{stream_id}")
async def cancel_stream(
    stream_id: str,
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    cancelled = provider_manager.cancel_stream(stream_id)
    return {"ok": cancelled, "stream_id": stream_id}


@router.post("/regenerate-with-overrides")
async def regenerate_with_timeline_overrides(
    body: RegenerateTimelineRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Thinking Timeline intervention: exclude a RAG source/chunk or change model and regenerate on a new branch."""
    c_res = await db.execute(
        select(Conversation).where(Conversation.id == body.conversation_id, Conversation.user_id == user.id)
    )
    conv = c_res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    m_res = await db.execute(
        select(Message).where(Message.id == body.assistant_message_id, Message.conversation_id == conv.id)
    )
    target_asst = m_res.scalar_one_or_none()
    if target_asst is None or target_asst.parent_id is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target message not found")

    p_res = await db.execute(select(Message).where(Message.id == target_asst.parent_id))
    user_msg = p_res.scalar_one_or_none()
    if user_msg is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent user message not found")

    live_cfg = await provider_manager.get_live_llm_settings(db)
    rag_chunks = await hybrid_search(
        db,
        query=user_msg.content,
        user_id=user.id,
        top_k=5,
        excluded_chunk_ids=set(body.excluded_chunk_ids),
    )
    sys_prompt = str(live_cfg.get("global_system_prompt", ""))
    if rag_chunks:
        rag_block = "\n".join(
            f"[DOC:{c['filename']}#chunk={c['chunk_id']}] {c['content'][:500]}" for c in rag_chunks
        )
        sys_prompt += f"\n\nRetrieved Knowledge Context:\n{rag_block}"

    model_name = body.model_override or target_asst.model_used or str(live_cfg.get("default_model"))
    params = GenerationParams(
        temperature=float(body.temperature_override if body.temperature_override is not None else live_cfg.get("temperature", 0.7)),
        max_tokens=int(live_cfg.get("max_tokens", 2048)),
    )
    req = ChatRequest(
        model=model_name,
        messages=[
            ChatMessageInput(role="system", content=sys_prompt),
            ChatMessageInput(role="user", content=user_msg.content),
        ],
        params=params,
    )

    content_parts: list[str] = []
    thinking_parts: list[str] = []
    tokens_in = 0
    tokens_out = 0
    async for ev in provider_manager.stream_with_fallback(db, req, user_id=user.id):
        if ev.type == "thinking":
            thinking_parts.append(ev.text)
        elif ev.type == "content":
            content_parts.append(ev.text)
        elif ev.type == "done":
            tokens_in = ev.tokens_in
            tokens_out = ev.tokens_out

    full_content = "".join(content_parts)
    evidence = analyze_evidence(full_content, rag_chunks)
    new_branch = f"timeline-edit-{target_asst.id}"
    new_msg = Message(
        conversation_id=conv.id,
        parent_id=user_msg.id,
        branch_name=new_branch,
        role="assistant",
        content=full_content,
        thinking_content="".join(thinking_parts) or None,
        citations_json=[
            {
                "chunk_id": c["chunk_id"],
                "document_id": c["document_id"],
                "filename": c["filename"],
                "page_number": c.get("page_number"),
                "excerpt": c["content"][:220],
            }
            for c in rag_chunks
        ],
        evidence_json=evidence,
        timeline_json=[
            {
                "step": "timeline_intervention",
                "excluded_chunk_ids": body.excluded_chunk_ids,
                "remaining_chunks": len(rag_chunks),
            }
        ],
        model_used=model_name,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
    )
    db.add(new_msg)
    await db.flush()
    conv.active_leaf_message_id = new_msg.id
    await db.commit()
    await db.refresh(new_msg)
    return {
        "message": {
            "id": new_msg.id,
            "parent_id": new_msg.parent_id,
            "branch_name": new_msg.branch_name,
            "content": new_msg.content,
            "citations": new_msg.citations_json,
            "evidence": new_msg.evidence_json,
            "timeline": new_msg.timeline_json,
        }
    }


@router.post("/self-consistency")
async def self_consistency_check(
    body: SelfConsistencyRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    live_cfg = await provider_manager.get_live_llm_settings(db)
    model_name = body.model or str(live_cfg.get("default_model", "hamta-offline-pro"))
    samples: list[str] = []
    for idx in range(body.samples):
        params = GenerationParams(temperature=0.4 + idx * 0.2, max_tokens=512)
        req = ChatRequest(
            model=model_name,
            messages=[ChatMessageInput(role="user", content=body.prompt)],
            params=params,
        )
        parts: list[str] = []
        async for ev in provider_manager.stream_with_fallback(db, req, user_id=user.id):
            if ev.type == "content":
                parts.append(ev.text)
        samples.append("".join(parts))
    return compute_self_consistency(samples)


@router.post("/context-budget")
async def get_context_budget(
    body: ContextBudgetRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    live_cfg = await provider_manager.get_live_llm_settings(db)
    hist_dicts: list[dict[str, Any]] = []
    if body.conversation_id is not None:
        c_res = await db.execute(
            select(Conversation).where(Conversation.id == body.conversation_id, Conversation.user_id == user.id)
        )
        conv = c_res.scalar_one_or_none()
        if conv:
            msgs = await get_branch_messages(db, conv)
            excluded = set(body.excluded_history_ids)
            hist_dicts = [{"id": m.id, "role": m.role, "content": m.content} for m in msgs if m.id not in excluded]

    rag_chunks: list[dict[str, Any]] = []
    if body.use_rag and body.prompt.strip():
        rag_chunks = await hybrid_search(
            db,
            query=body.prompt,
            user_id=user.id,
            top_k=5,
            doc_ids=body.rag_doc_ids,
            excluded_chunk_ids=set(body.excluded_chunk_ids),
        )

    mem_text = ""
    if user.memory_enabled:
        mem_res = await db.execute(
            select(UserMemory).where(UserMemory.user_id == user.id, UserMemory.is_active.is_(True))
        )
        mem_text = "\n".join(m.content for m in mem_res.scalars().all())

    return compute_context_budget(
        num_ctx=int(live_cfg.get("num_ctx", 8192)),
        max_tokens=int(live_cfg.get("max_tokens", 2048)),
        system_prompt=str(live_cfg.get("global_system_prompt", "")),
        memories_text=mem_text,
        rag_chunks=rag_chunks,
        history_messages=hist_dicts,
        current_prompt=body.prompt,
    )


@router.post("/compress-history")
async def compress_history(
    body: ContextBudgetRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if body.conversation_id is None:
        return {"summary": "", "kept_messages": [], "saved_tokens": 0}
    c_res = await db.execute(
        select(Conversation).where(Conversation.id == body.conversation_id, Conversation.user_id == user.id)
    )
    conv = c_res.scalar_one_or_none()
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    msgs = await get_branch_messages(db, conv)
    hist_dicts = [{"id": m.id, "role": m.role, "content": m.content} for m in msgs]
    return compress_history_extractive(hist_dicts, keep_recent=2)


@router.post("/route-preview")
async def preview_route(
    body: ChatStreamRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    live_cfg = await provider_manager.get_live_llm_settings(db)
    available_models = await provider_manager.list_all_models(db)
    return await route_request(
        db=db,
        prompt=body.prompt,
        role=user.role,
        available_models=available_models,
        default_model=str(live_cfg.get("default_model", "hamta-offline-pro")),
        has_images=bool(body.images),
        has_rag=body.use_rag,
        override_model=body.model_override,
        override_persona_id=body.persona_id,
        router_enabled=body.router_enabled,
    )
