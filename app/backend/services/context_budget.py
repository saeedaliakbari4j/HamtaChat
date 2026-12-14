from __future__ import annotations

from typing import Any

from app.backend.rag.parser import estimate_tokens


def compute_context_budget(
    num_ctx: int,
    max_tokens: int,
    system_prompt: str,
    memories_text: str,
    rag_chunks: list[dict[str, Any]],
    history_messages: list[dict[str, Any]],
    current_prompt: str,
) -> dict[str, Any]:
    """Break down token budget across system, memories, RAG docs, history items, and prompt."""
    sys_tok = estimate_tokens(system_prompt)
    mem_tok = estimate_tokens(memories_text)
    rag_items = [
        {
            "chunk_id": c.get("chunk_id"),
            "filename": c.get("filename"),
            "tokens": estimate_tokens(c.get("content", "")),
            "preview": c.get("content", "")[:100],
        }
        for c in rag_chunks
    ]
    rag_tok = sum(item["tokens"] for item in rag_items)

    hist_items = [
        {
            "message_id": m.get("id"),
            "role": m.get("role"),
            "tokens": estimate_tokens(m.get("content", "")),
            "preview": m.get("content", "")[:100],
        }
        for m in history_messages
    ]
    hist_tok = sum(item["tokens"] for item in hist_items)
    prompt_tok = estimate_tokens(current_prompt)
    used_tok = sys_tok + mem_tok + rag_tok + hist_tok + prompt_tok
    available = max(1, num_ctx - max_tokens)
    utilization_pct = round(min(100.0, (used_tok / available) * 100.0), 1)

    return {
        "num_ctx": num_ctx,
        "reserved_output": max_tokens,
        "available_input_budget": available,
        "used_tokens": used_tok,
        "utilization_pct": utilization_pct,
        "is_over_budget": used_tok > available,
        "segments": {
            "system": sys_tok,
            "memories": mem_tok,
            "rag_docs": rag_tok,
            "history": hist_tok,
            "current_prompt": prompt_tok,
        },
        "rag_items": rag_items,
        "history_items": hist_items,
    }


def compress_history_extractive(history_messages: list[dict[str, Any]], keep_recent: int = 2) -> dict[str, Any]:
    """Fast 100% offline extractive compression of older turns to reclaim context budget."""
    if len(history_messages) <= keep_recent:
        return {
            "summary": "",
            "kept_messages": history_messages,
            "saved_tokens": 0,
        }

    older = history_messages[:-keep_recent]
    recent = history_messages[-keep_recent:]
    before_tokens = sum(estimate_tokens(m.get("content", "")) for m in older)

    lines: list[str] = ["[Compressed Conversation Summary]"]
    for m in older:
        role_lbl = "User" if m.get("role") == "user" else "Assistant"
        snippet = " ".join(str(m.get("content", "")).split())[:160]
        lines.append(f"- {role_lbl}: {snippet}")

    summary = "\n".join(lines)
    after_tokens = estimate_tokens(summary)
    return {
        "summary": summary,
        "kept_messages": recent,
        "saved_tokens": max(0, before_tokens - after_tokens),
    }
