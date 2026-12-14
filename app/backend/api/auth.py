from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.config import get_settings
from app.backend.database import get_db
from app.backend.dependencies import get_current_user
from app.backend.models import AuditLog, InviteCode, Role, User, UserSession
from app.backend.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    PreferencesUpdate,
    RegisterRequest,
)
from app.backend.security import (
    REFRESH_COOKIE_NAME,
    clear_auth_cookies,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    set_auth_cookies,
    sha256_hex,
    verify_password,
)
from app.backend.services.quota import get_system_setting

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _serialize_user(user: User) -> dict[str, Any]:
    return {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "is_active": user.is_active,
        "must_change_password": user.must_change_password,
        "preferred_language": user.preferred_language,
        "theme": user.theme,
        "memory_enabled": user.memory_enabled,
        "bonus_credits": user.bonus_credits,
        "role": {
            "id": user.role.id,
            "name": user.role.name,
            "display_name": user.role.display_name,
            "is_admin": user.role.is_admin,
            "can_upload_rag": user.role.can_upload_rag,
            "can_use_arena": user.role.can_use_arena,
            "can_use_tools": user.role.can_use_tools,
            "daily_message_limit": user.role.daily_message_limit,
            "daily_credit_budget": user.role.daily_credit_budget,
            "allowed_models": user.role.allowed_models_json,
        },
    }


async def _issue_session_cookies(
    db: AsyncSession,
    user: User,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    settings = get_settings()
    session_id = secrets.token_urlsafe(24)
    refresh_tok = create_refresh_token(user.id, session_id)
    access_tok = create_access_token(user.id, session_id, user.role.name, user.role.is_admin)

    db.add(
        UserSession(
            id=session_id,
            user_id=user.id,
            refresh_token_hash=sha256_hex(refresh_tok),
            user_agent=(request.headers.get("user-agent") or "")[:500],
            ip_address=request.client.host if request.client else None,
            expires_at=datetime.now(UTC) + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    await db.commit()
    csrf = set_auth_cookies(response, access_tok, refresh_tok)
    return {"user": _serialize_user(user), "csrf_token": csrf, "access_token": access_tok}


@router.post("/login")
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(User).where(User.username == body.username.strip()))
    user = res.scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")
    if not user.is_active:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is disabled")

    db.add(
        AuditLog(
            actor_user_id=user.id,
            action="auth.login",
            target_type="user",
            target_id=str(user.id),
            ip_address=request.client.host if request.client else None,
        )
    )
    return await _issue_session_cookies(db, user, request, response)


@router.post("/register", status_code=status.HTTP_201_CREATED)
async def register(
    body: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    reg_mode = str(await get_system_setting(db, "registration_mode", "open"))
    if reg_mode == "closed":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Registration is currently closed")

    username = body.username.strip()
    existing = await db.execute(select(User).where(User.username == username))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists")

    role_id: int | None = None
    invite_obj: InviteCode | None = None
    if reg_mode == "invite_only" or body.invite_code:
        if not body.invite_code:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invite code is required")
        inv_res = await db.execute(select(InviteCode).where(InviteCode.code == body.invite_code.strip()))
        invite_obj = inv_res.scalar_one_or_none()
        if invite_obj is None or not invite_obj.is_active or invite_obj.uses_count >= invite_obj.max_uses:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or exhausted invite code")
        if invite_obj.expires_at:
            exp = invite_obj.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=UTC)
            if exp < datetime.now(UTC):
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invite code expired")
        role_id = invite_obj.role_id
        invite_obj.uses_count += 1

    if role_id is None:
        r_res = await db.execute(select(Role).where(Role.name == "default"))
        default_role = r_res.scalar_one()
        role_id = default_role.id

    user = User(
        username=username,
        email=body.email,
        password_hash=hash_password(body.password),
        role_id=role_id,
        is_active=True,
        must_change_password=False,
        preferred_language="fa",
        theme="dark",
    )
    db.add(user)
    await db.flush()
    await db.refresh(user, attribute_names=["role"])
    db.add(
        AuditLog(
            actor_user_id=user.id,
            action="auth.register",
            target_type="user",
            target_id=str(user.id),
            ip_address=request.client.host if request.client else None,
        )
    )
    return await _issue_session_cookies(db, user, request, response)


@router.post("/refresh")
async def refresh_session(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    refresh_tok = request.cookies.get(REFRESH_COOKIE_NAME)
    if not refresh_tok:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing refresh token")
    try:
        payload = decode_token(refresh_tok)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token") from exc

    if payload.get("type") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token type")

    sid = payload.get("sid", "")
    sess_res = await db.execute(select(UserSession).where(UserSession.id == sid))
    session_obj = sess_res.scalar_one_or_none()
    if (
        session_obj is None
        or session_obj.revoked_at is not None
        or session_obj.refresh_token_hash != sha256_hex(refresh_tok)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session revoked or invalid")

    user_res = await db.execute(select(User).where(User.id == int(payload["sub"])))
    user = user_res.scalar_one_or_none()
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User inactive")

    new_refresh = create_refresh_token(user.id, sid)
    new_access = create_access_token(user.id, sid, user.role.name, user.role.is_admin)
    session_obj.refresh_token_hash = sha256_hex(new_refresh)
    await db.commit()
    csrf = set_auth_cookies(response, new_access, new_refresh)
    return {"user": _serialize_user(user), "csrf_token": csrf}


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    token = request.cookies.get("hc_access_token")
    if token:
        try:
            payload = decode_token(token)
            sid = payload.get("sid")
            if sid:
                sess_res = await db.execute(select(UserSession).where(UserSession.id == sid))
                sess = sess_res.scalar_one_or_none()
                if sess and sess.revoked_at is None:
                    sess.revoked_at = datetime.now(UTC)
                    await db.commit()
        except Exception:
            pass
    clear_auth_cookies(response)
    return {"ok": True}


@router.post("/change-password")
async def change_password(
    body: ChangePasswordRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    db.add(
        AuditLog(
            actor_user_id=user.id,
            action="auth.change_password",
            target_type="user",
            target_id=str(user.id),
        )
    )
    await db.commit()
    return {"ok": True, "user": _serialize_user(user)}


@router.get("/me")
async def get_me(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    reg_mode = str(await get_system_setting(db, "registration_mode", "open"))
    tz = str(await get_system_setting(db, "timezone", "Asia/Tehran"))
    return {
        "user": _serialize_user(user),
        "csrf_token": request.cookies.get("hc_csrf_token"),
        "system": {"registration_mode": reg_mode, "timezone": tz},
    }


@router.get("/public-config")
async def get_public_config(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    reg_mode = str(await get_system_setting(db, "registration_mode", "open"))
    tz = str(await get_system_setting(db, "timezone", "Asia/Tehran"))
    return {"registration_mode": reg_mode, "timezone": tz}


@router.patch("/preferences")
async def update_preferences(
    body: PreferencesUpdate,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if body.preferred_language is not None:
        user.preferred_language = body.preferred_language
    if body.theme is not None:
        user.theme = body.theme
    if body.memory_enabled is not None:
        user.memory_enabled = body.memory_enabled
    await db.commit()
    return {"user": _serialize_user(user)}
