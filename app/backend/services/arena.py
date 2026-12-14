from __future__ import annotations

import asyncio
import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.models import ArenaMatch, ArenaRating
from app.backend.providers.base import ChatMessageInput, ChatRequest, GenerationParams
from app.backend.providers.manager import provider_manager


async def run_arena_battle(
    db: AsyncSession,
    user_id: int,
    prompt: str,
    targets: list[dict[str, str]],
    system_prompt: str = "",
) -> dict[str, Any]:
    """Send the same prompt concurrently to 2-4 models and store the match."""
    if len(targets) < 2 or len(targets) > 4:
        raise ValueError("Arena requires between 2 and 4 models.")

    live_cfg = await provider_manager.get_live_llm_settings(db)
    params = GenerationParams(
        temperature=float(live_cfg.get("temperature", 0.7)),
        top_p=float(live_cfg.get("top_p", 0.9)),
        max_tokens=int(live_cfg.get("max_tokens", 1024)),
        num_ctx=int(live_cfg.get("num_ctx", 8192)),
    )
    ordered = await provider_manager.get_ordered_providers(db)
    prov_by_name = {cfg.name: prov for cfg, prov in ordered}

    async def _run_one(target: dict[str, str]) -> dict[str, Any]:
        model_name = target["model"]
        prov_name = target.get("provider_name") or (ordered[0][0].name if ordered else "")
        prov = prov_by_name.get(prov_name) or (ordered[0][1] if ordered else None)
        if prov is None:
            return {
                "model": model_name,
                "provider_name": prov_name,
                "content": "",
                "thinking": "",
                "latency_ms": 0,
                "tokens_out": 0,
                "error": "Provider not found or disabled",
            }
        msgs = []
        if system_prompt:
            msgs.append(ChatMessageInput(role="system", content=system_prompt))
        msgs.append(ChatMessageInput(role="user", content=prompt))
        req = ChatRequest(model=model_name, messages=msgs, params=params)
        t0 = time.perf_counter()
        content_parts: list[str] = []
        thinking_parts: list[str] = []
        tokens_out = 0
        try:
            async for ev in prov.stream_chat(req):
                if ev.type == "thinking":
                    thinking_parts.append(ev.text)
                elif ev.type == "content":
                    content_parts.append(ev.text)
                elif ev.type == "done":
                    tokens_out = ev.tokens_out
            return {
                "model": model_name,
                "provider_name": prov.name,
                "content": "".join(content_parts),
                "thinking": "".join(thinking_parts),
                "latency_ms": int((time.perf_counter() - t0) * 1000),
                "tokens_out": tokens_out,
                "error": None,
            }
        except Exception as exc:
            return {
                "model": model_name,
                "provider_name": prov.name,
                "content": "".join(content_parts),
                "thinking": "".join(thinking_parts),
                "latency_ms": int((time.perf_counter() - t0) * 1000),
                "tokens_out": tokens_out,
                "error": str(exc),
            }

    responses = await asyncio.gather(*[_run_one(t) for t in targets])
    match = ArenaMatch(user_id=user_id, prompt=prompt, responses_json=list(responses))
    db.add(match)
    await db.commit()
    await db.refresh(match)

    return {
        "match_id": match.id,
        "prompt": match.prompt,
        "responses": match.responses_json,
        "winner_model": match.winner_model,
        "is_tie": match.is_tie,
        "created_at": match.created_at.isoformat(),
    }


async def _get_or_create_rating(db: AsyncSession, model_key: str) -> ArenaRating:
    res = await db.execute(select(ArenaRating).where(ArenaRating.model_key == model_key))
    row = res.scalar_one_or_none()
    if row is None:
        row = ArenaRating(model_key=model_key, elo_rating=1200.0)
        db.add(row)
        await db.flush()
    return row


async def vote_arena_match(
    db: AsyncSession,
    match: ArenaMatch,
    winner_model: str | None,
    is_tie: bool = False,
) -> dict[str, Any]:
    if match.winner_model or match.is_tie:
        raise ValueError("Match already voted")

    models = [r["model"] for r in match.responses_json]
    if not is_tie and winner_model not in models:
        raise ValueError("Winner model was not part of this arena match")

    match.winner_model = None if is_tie else winner_model
    match.is_tie = is_tie

    ratings = {m: await _get_or_create_rating(db, m) for m in models}
    k = 32.0

    if is_tie:
        for i in range(len(models)):
            for j in range(i + 1, len(models)):
                ra = ratings[models[i]]
                rb = ratings[models[j]]
                ea = 1.0 / (1.0 + 10.0 ** ((rb.elo_rating - ra.elo_rating) / 400.0))
                eb = 1.0 - ea
                ra.elo_rating += k * (0.5 - ea)
                rb.elo_rating += k * (0.5 - eb)
            ratings[models[i]].ties += 1
            ratings[models[i]].matches_count += 1
    else:
        assert winner_model is not None
        rw = ratings[winner_model]
        rw.wins += 1
        rw.matches_count += 1
        for m in models:
            if m == winner_model:
                continue
            rl = ratings[m]
            ew = 1.0 / (1.0 + 10.0 ** ((rl.elo_rating - rw.elo_rating) / 400.0))
            el = 1.0 - ew
            rw.elo_rating += k * (1.0 - ew)
            rl.elo_rating += k * (0.0 - el)
            rl.losses += 1
            rl.matches_count += 1

    await db.commit()
    return {
        "match_id": match.id,
        "winner_model": match.winner_model,
        "is_tie": match.is_tie,
    }
