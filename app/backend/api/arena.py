from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.database import get_db
from app.backend.dependencies import get_current_user
from app.backend.models import ArenaMatch, ArenaRating, User
from app.backend.schemas import ArenaRunRequest, ArenaVoteRequest
from app.backend.services.arena import run_arena_battle, vote_arena_match

router = APIRouter(prefix="/api/arena", tags=["arena"])


@router.post("/run")
async def run_arena(
    body: ArenaRunRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not user.role.can_use_arena and not user.role.is_admin:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Arena access disabled for your role")
    try:
        return await run_arena_battle(
            db=db,
            user_id=user.id,
            prompt=body.prompt,
            targets=body.targets,
            system_prompt=body.system_prompt,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/vote")
async def vote_arena(
    body: ArenaVoteRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(
        select(ArenaMatch).where(ArenaMatch.id == body.match_id, ArenaMatch.user_id == user.id)
    )
    match = res.scalar_one_or_none()
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Arena match not found")
    try:
        return await vote_arena_match(db, match, winner_model=body.winner_model, is_tie=body.is_tie)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/leaderboard")
async def get_leaderboard(
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(ArenaRating).order_by(ArenaRating.elo_rating.desc()))
    return [
        {
            "model_key": r.model_key,
            "elo_rating": round(r.elo_rating, 1),
            "wins": r.wins,
            "losses": r.losses,
            "ties": r.ties,
            "matches_count": r.matches_count,
        }
        for r in res.scalars().all()
    ]


@router.get("/history")
async def get_arena_history(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(
        select(ArenaMatch).where(ArenaMatch.user_id == user.id).order_by(ArenaMatch.id.desc()).limit(25)
    )
    return [
        {
            "match_id": m.id,
            "prompt": m.prompt,
            "responses": m.responses_json,
            "winner_model": m.winner_model,
            "is_tie": m.is_tie,
            "created_at": m.created_at.isoformat(),
        }
        for m in res.scalars().all()
    ]
