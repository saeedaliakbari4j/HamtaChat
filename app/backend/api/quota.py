from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.database import get_db
from app.backend.dependencies import get_current_user
from app.backend.models import CreditLedger, User
from app.backend.schemas import QuotaEstimateRequest
from app.backend.services.quota import estimate_prompt_credits, get_quota_status

router = APIRouter(prefix="/api/quota", tags=["quota"])


@router.get("/me")
async def my_quota(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_quota_status(db, user)


@router.post("/estimate")
async def estimate_cost(
    body: QuotaEstimateRequest,
    _user: User = Depends(get_current_user),
) -> dict[str, Any]:
    return estimate_prompt_credits(
        prompt=body.prompt,
        context_tokens=body.context_tokens,
        has_images=body.has_images,
        use_tools=body.use_tools,
        use_rag=body.use_rag,
        model_name=body.model_name,
    )


@router.get("/ledger")
async def my_ledger(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(
        select(CreditLedger).where(CreditLedger.user_id == user.id).order_by(CreditLedger.id.desc()).limit(50)
    )
    return [
        {
            "id": r.id,
            "delta": r.delta,
            "balance_after": r.balance_after,
            "reason": r.reason,
            "created_at": r.created_at.isoformat(),
        }
        for r in res.scalars().all()
    ]
