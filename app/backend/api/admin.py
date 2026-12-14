from __future__ import annotations

import json
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.database import get_db
from app.backend.dependencies import require_admin
from app.backend.models import (
    AuditLog,
    InviteCode,
    LLMPreset,
    LLMProviderConfig,
    LLMSettingsVersion,
    MCPServer,
    Persona,
    Role,
    SystemSetting,
    UsageMetric,
    User,
    UserSession,
)
from app.backend.providers.manager import build_provider_instance, provider_manager
from app.backend.schemas import (
    AdminResetPasswordRequest,
    AdminUserCreate,
    AdminUserUpdate,
    CopilotExecuteRequest,
    CopilotProposeRequest,
    InviteCreateRequest,
    LLMSettingsUpdate,
    MCPServerCreate,
    PersonaCreateUpdate,
    PresetCreateRequest,
    ProviderCreateUpdate,
    QuotaGrantRequest,
    RoleCreateUpdate,
    SystemSettingsUpdate,
)
from app.backend.security import encrypt_secret, hash_password, mask_secret
from app.backend.services.admin_copilot import execute_copilot_proposal, propose_copilot_changes
from app.backend.services.quota import grant_bonus_credits
from app.backend.tools.mcp_client import discover_mcp_tools

router = APIRouter(prefix="/api/admin", tags=["admin"])


def _audit(
    db: AsyncSession,
    admin: User,
    action: str,
    target_type: str,
    target_id: str,
    details: dict[str, Any],
    request: Request | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_user_id=admin.id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            details_json=details,
            ip_address=request.client.host if request and request.client else None,
        )
    )


# ---------------- Users ----------------
@router.get("/users")
async def list_users(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(User).order_by(User.id.asc()))
    return [
        {
            "id": u.id,
            "username": u.username,
            "email": u.email,
            "role_id": u.role_id,
            "role_name": u.role.name,
            "role_display": u.role.display_name,
            "is_active": u.is_active,
            "must_change_password": u.must_change_password,
            "custom_daily_message_limit": u.custom_daily_message_limit,
            "custom_daily_credit_budget": u.custom_daily_credit_budget,
            "bonus_credits": u.bonus_credits,
            "created_at": u.created_at.isoformat(),
        }
        for u in res.scalars().all()
    ]


@router.post("/users", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: AdminUserCreate,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exists = await db.execute(select(User).where(User.username == body.username.strip()))
    if exists.scalar_one_or_none() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username already exists")
    u = User(
        username=body.username.strip(),
        email=body.email,
        password_hash=hash_password(body.password),
        role_id=body.role_id,
        custom_daily_message_limit=body.custom_daily_message_limit,
        custom_daily_credit_budget=body.custom_daily_credit_budget,
        must_change_password=body.must_change_password,
    )
    db.add(u)
    await db.flush()
    _audit(db, admin, "admin.user.create", "user", str(u.id), {"username": u.username}, request)
    await db.commit()
    return {"id": u.id, "username": u.username}


@router.patch("/users/{user_id}")
async def update_user(
    user_id: int,
    body: AdminUserUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(User).where(User.id == user_id))
    u = res.scalar_one_or_none()
    if u is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    if body.email is not None:
        u.email = body.email
    if body.role_id is not None:
        u.role_id = body.role_id
    if body.is_active is not None:
        u.is_active = body.is_active
    if body.clear_custom_limits:
        u.custom_daily_message_limit = None
        u.custom_daily_credit_budget = None
    else:
        if body.custom_daily_message_limit is not None:
            u.custom_daily_message_limit = body.custom_daily_message_limit
        if body.custom_daily_credit_budget is not None:
            u.custom_daily_credit_budget = body.custom_daily_credit_budget
    _audit(db, admin, "admin.user.update", "user", str(u.id), body.model_dump(exclude_none=True), request)
    await db.commit()
    return {"ok": True}


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: int,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if user_id == admin.id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot delete yourself")
    res = await db.execute(select(User).where(User.id == user_id))
    u = res.scalar_one_or_none()
    if u is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    _audit(db, admin, "admin.user.delete", "user", str(u.id), {"username": u.username}, request)
    await db.delete(u)
    await db.commit()
    return {"ok": True}


@router.post("/users/{user_id}/reset-password")
async def reset_user_password(
    user_id: int,
    body: AdminResetPasswordRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(User).where(User.id == user_id))
    u = res.scalar_one_or_none()
    if u is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    u.password_hash = hash_password(body.new_password)
    u.must_change_password = body.must_change_password
    _audit(db, admin, "admin.user.reset_password", "user", str(u.id), {}, request)
    await db.commit()
    return {"ok": True}


@router.post("/users/{user_id}/force-logout")
async def force_logout_user(
    user_id: int,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(
        select(UserSession).where(UserSession.user_id == user_id, UserSession.revoked_at.is_(None))
    )
    now = datetime.now(UTC)
    count = 0
    for s in res.scalars().all():
        s.revoked_at = now
        count += 1
    _audit(db, admin, "admin.user.force_logout", "user", str(user_id), {"revoked_sessions": count}, request)
    await db.commit()
    return {"ok": True, "revoked_sessions": count}


# ---------------- Roles, Invites, Quota Economy ----------------
@router.get("/roles")
async def list_roles(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(Role).order_by(Role.id.asc()))
    return [
        {
            "id": r.id,
            "name": r.name,
            "display_name": r.display_name,
            "daily_message_limit": r.daily_message_limit,
            "daily_credit_budget": r.daily_credit_budget,
            "can_upload_rag": r.can_upload_rag,
            "can_use_arena": r.can_use_arena,
            "can_use_tools": r.can_use_tools,
            "is_admin": r.is_admin,
            "allowed_models_json": r.allowed_models_json,
        }
        for r in res.scalars().all()
    ]


@router.post("/roles", status_code=status.HTTP_201_CREATED)
async def create_role(
    body: RoleCreateUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    r = Role(**body.model_dump())
    db.add(r)
    await db.flush()
    _audit(db, admin, "admin.role.create", "role", str(r.id), {"name": r.name}, request)
    await db.commit()
    return {"id": r.id, "name": r.name}


@router.patch("/roles/{role_id}")
async def update_role(
    role_id: int,
    body: RoleCreateUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(Role).where(Role.id == role_id))
    r = res.scalar_one_or_none()
    if r is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Role not found")
    for k, v in body.model_dump().items():
        setattr(r, k, v)
    _audit(db, admin, "admin.role.update", "role", str(r.id), body.model_dump(), request)
    await db.commit()
    return {"ok": True}


@router.get("/invites")
async def list_invites(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(InviteCode).order_by(InviteCode.id.desc()))
    return [
        {
            "id": i.id,
            "code": i.code,
            "role_id": i.role_id,
            "max_uses": i.max_uses,
            "uses_count": i.uses_count,
            "is_active": i.is_active,
            "expires_at": i.expires_at.isoformat() if i.expires_at else None,
        }
        for i in res.scalars().all()
    ]


@router.post("/invites", status_code=status.HTTP_201_CREATED)
async def create_invite(
    body: InviteCreateRequest,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    code = f"HM-{secrets.token_hex(4).upper()}"
    inv = InviteCode(
        code=code,
        role_id=body.role_id,
        max_uses=body.max_uses,
        expires_at=datetime.now(UTC) + timedelta(hours=body.expires_hours) if body.expires_hours else None,
        created_by=admin.id,
        is_active=True,
    )
    db.add(inv)
    await db.commit()
    await db.refresh(inv)
    return {"id": inv.id, "code": inv.code, "max_uses": inv.max_uses}


@router.post("/quota/grant")
async def grant_credits(
    body: QuotaGrantRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(User).where(User.id == body.user_id))
    target = res.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")
    new_bal = await grant_bonus_credits(db, target, delta=body.delta, reason=body.reason, actor_user_id=admin.id)
    _audit(
        db,
        admin,
        "admin.quota.grant",
        "user",
        str(target.id),
        {"delta": body.delta, "balance_after": new_bal, "reason": body.reason},
        request,
    )
    await db.commit()
    return {"user_id": target.id, "bonus_credits": new_bal}


# ---------------- Providers & Models ----------------
@router.get("/providers")
async def list_providers(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(LLMProviderConfig).order_by(LLMProviderConfig.priority.asc()))
    return [
        {
            "id": p.id,
            "name": p.name,
            "provider_type": p.provider_type,
            "base_url": p.base_url,
            "api_key_masked": mask_secret(p.api_key_encrypted),
            "is_enabled": p.is_enabled,
            "priority": p.priority,
            "is_default": p.is_default,
            "default_model": p.default_model,
            "timeout_sec": p.timeout_sec,
        }
        for p in res.scalars().all()
    ]


@router.post("/providers", status_code=status.HTTP_201_CREATED)
async def create_provider(
    body: ProviderCreateUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if body.is_default:
        others = await db.execute(select(LLMProviderConfig))
        for o in others.scalars().all():
            o.is_default = False
    p = LLMProviderConfig(
        name=body.name,
        provider_type=body.provider_type,
        base_url=body.base_url,
        api_key_encrypted=encrypt_secret(body.api_key),
        is_enabled=body.is_enabled,
        priority=body.priority,
        is_default=body.is_default,
        default_model=body.default_model,
        extra_headers_json=body.extra_headers_json,
        timeout_sec=body.timeout_sec,
    )
    db.add(p)
    await db.flush()
    _audit(db, admin, "admin.provider.create", "provider", str(p.id), {"name": p.name}, request)
    await db.commit()
    return {"id": p.id, "name": p.name}


@router.patch("/providers/{provider_id}")
async def update_provider(
    provider_id: int,
    body: ProviderCreateUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(LLMProviderConfig).where(LLMProviderConfig.id == provider_id))
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Provider not found")
    if body.is_default:
        others = await db.execute(select(LLMProviderConfig))
        for o in others.scalars().all():
            o.is_default = False
    p.name = body.name
    p.provider_type = body.provider_type
    p.base_url = body.base_url
    if body.api_key:
        p.api_key_encrypted = encrypt_secret(body.api_key)
    p.is_enabled = body.is_enabled
    p.priority = body.priority
    p.is_default = body.is_default
    p.default_model = body.default_model
    p.extra_headers_json = body.extra_headers_json
    p.timeout_sec = body.timeout_sec
    _audit(db, admin, "admin.provider.update", "provider", str(p.id), {"name": p.name}, request)
    await db.commit()
    return {"ok": True}


@router.delete("/providers/{provider_id}")
async def delete_provider(
    provider_id: int,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(LLMProviderConfig).where(LLMProviderConfig.id == provider_id))
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Provider not found")
    await db.delete(p)
    await db.commit()
    return {"ok": True}


@router.post("/providers/{provider_id}/test")
async def test_provider(
    provider_id: int,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(LLMProviderConfig).where(LLMProviderConfig.id == provider_id))
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Provider not found")
    inst = build_provider_instance(p)
    health = await inst.health_check()
    models: list[dict[str, Any]] = []
    if health.ok:
        try:
            models = [{"name": m.name, "loaded": m.loaded, "vram_bytes": m.vram_bytes} for m in await inst.list_models()]
        except Exception:
            pass
    return {
        "ok": health.ok,
        "latency_ms": health.latency_ms,
        "message": health.message,
        "models": models,
    }


@router.post("/providers/{provider_id}/model-action")
async def provider_model_action(
    provider_id: int,
    action: str,
    model: str,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(LLMProviderConfig).where(LLMProviderConfig.id == provider_id))
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Provider not found")
    inst = build_provider_instance(p)
    if action == "load":
        return await inst.load_model(model)
    if action == "unload":
        return await inst.unload_model(model)
    raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Action must be load or unload")


# ---------------- Live LLM Settings, Presets, Versions, Rollback ----------------
@router.get("/llm-settings")
async def get_llm_settings(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    live = await provider_manager.get_live_llm_settings(db)
    v_res = await db.execute(select(LLMSettingsVersion).order_by(LLMSettingsVersion.version_num.desc()).limit(30))
    versions = [
        {
            "id": v.id,
            "version_num": v.version_num,
            "summary": v.summary,
            "is_active": v.is_active,
            "config_json": v.config_json,
            "created_at": v.created_at.isoformat(),
        }
        for v in v_res.scalars().all()
    ]
    return {"config": live, "versions": versions}


@router.put("/llm-settings")
async def update_llm_settings(
    body: LLMSettingsUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cur = await provider_manager.get_live_llm_settings(db)
    cur.update(body.config)
    v_res = await db.execute(select(LLMSettingsVersion).order_by(LLMSettingsVersion.version_num.desc()))
    latest = v_res.scalars().first()
    next_ver = (latest.version_num + 1) if latest else 1
    active_res = await db.execute(select(LLMSettingsVersion).where(LLMSettingsVersion.is_active.is_(True)))
    for v in active_res.scalars().all():
        v.is_active = False
    new_v = LLMSettingsVersion(
        version_num=next_ver,
        config_json=cur,
        summary=body.summary,
        created_by=admin.id,
        is_active=True,
    )
    db.add(new_v)
    provider_manager.configure_concurrency(int(cur.get("max_concurrency", 8)))
    _audit(db, admin, "admin.llm_settings.update", "llm_settings", str(next_ver), {"summary": body.summary}, request)
    await db.commit()
    return {"version_num": next_ver, "config": cur}


@router.post("/llm-settings/rollback/{version_num}")
async def rollback_llm_settings(
    version_num: int,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target_res = await db.execute(select(LLMSettingsVersion).where(LLMSettingsVersion.version_num == version_num))
    target = target_res.scalar_one_or_none()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Settings version not found")
    active_res = await db.execute(select(LLMSettingsVersion).where(LLMSettingsVersion.is_active.is_(True)))
    for v in active_res.scalars().all():
        v.is_active = False
    target.is_active = True
    _audit(db, admin, "admin.llm_settings.rollback", "llm_settings", str(version_num), {}, request)
    await db.commit()
    return {"ok": True, "active_version": version_num, "config": target.config_json}


@router.get("/presets")
async def list_presets(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(LLMPreset).order_by(LLMPreset.id.asc()))
    return [
        {"id": p.id, "name": p.name, "description": p.description, "config_json": p.config_json}
        for p in res.scalars().all()
    ]


@router.post("/presets", status_code=status.HTTP_201_CREATED)
async def create_preset(
    body: PresetCreateRequest,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    p = LLMPreset(name=body.name, description=body.description, config_json=body.config_json, created_by=admin.id)
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return {"id": p.id, "name": p.name}


# ---------------- Personas & MCP ----------------
@router.post("/personas", status_code=status.HTTP_201_CREATED)
async def create_persona(
    body: PersonaCreateUpdate,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    p = Persona(**body.model_dump(), is_builtin=False, created_by=admin.id)
    db.add(p)
    await db.commit()
    await db.refresh(p)
    return {"id": p.id, "name": p.name, "slug": p.slug}


@router.get("/mcp")
async def list_mcp_servers(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(MCPServer).order_by(MCPServer.id.asc()))
    return [
        {
            "id": s.id,
            "name": s.name,
            "transport": s.transport,
            "command_or_url": s.command_or_url,
            "args_json": s.args_json,
            "is_enabled": s.is_enabled,
            "tools_cache": s.tools_cache_json,
        }
        for s in res.scalars().all()
    ]


@router.post("/mcp", status_code=status.HTTP_201_CREATED)
async def create_mcp_server(
    body: MCPServerCreate,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    srv = MCPServer(
        name=body.name,
        transport=body.transport,
        command_or_url=body.command_or_url,
        args_json=body.args_json,
        env_encrypted=encrypt_secret(json.dumps(body.env_json)) if body.env_json else None,
        is_enabled=body.is_enabled,
    )
    db.add(srv)
    await db.commit()
    await db.refresh(srv)
    return {"id": srv.id, "name": srv.name}


@router.post("/mcp/{server_id}/discover")
async def discover_mcp(
    server_id: int,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(MCPServer).where(MCPServer.id == server_id))
    srv = res.scalar_one_or_none()
    if srv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="MCP server not found")
    tools = await discover_mcp_tools(srv)
    srv.tools_cache_json = tools
    await db.commit()
    return {"tools": tools}


# ---------------- System Settings, Live Status, Analytics, Audit Logs, Copilot ----------------
@router.get("/system-settings")
async def get_system_settings(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await db.execute(select(SystemSetting))
    return {row.key: row.value_json for row in res.scalars().all()}


@router.patch("/system-settings")
async def update_system_settings(
    body: SystemSettingsUpdate,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    updates = body.model_dump(exclude_none=True)
    for k, v in updates.items():
        res = await db.execute(select(SystemSetting).where(SystemSetting.key == k))
        row = res.scalar_one_or_none()
        if row:
            row.value_json = v
        else:
            db.add(SystemSetting(key=k, value_json=v))
    _audit(db, admin, "admin.system_settings.update", "system", "settings", updates, request)
    await db.commit()
    return await get_system_settings(admin, db)


@router.get("/live-status")
async def live_status(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await provider_manager.get_live_status(db)


@router.get("/analytics")
async def get_analytics(
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    agg_res = await db.execute(
        select(
            func.count(UsageMetric.id),
            func.coalesce(func.sum(UsageMetric.tokens_in), 0),
            func.coalesce(func.sum(UsageMetric.tokens_out), 0),
            func.coalesce(func.avg(UsageMetric.latency_ms), 0),
            func.coalesce(func.sum(UsageMetric.estimated_cost), 0.0),
        )
    )
    cnt, tin, tout, avg_lat, cost = agg_res.one()

    by_model_res = await db.execute(
        select(
            UsageMetric.model_name,
            func.count(UsageMetric.id),
            func.coalesce(func.sum(UsageMetric.tokens_out), 0),
            func.coalesce(func.avg(UsageMetric.tokens_per_sec), 0.0),
        ).group_by(UsageMetric.model_name)
    )
    return {
        "total_requests": int(cnt or 0),
        "total_tokens_in": int(tin or 0),
        "total_tokens_out": int(tout or 0),
        "avg_latency_ms": round(float(avg_lat or 0.0), 1),
        "estimated_cost_usd": round(float(cost or 0.0), 6),
        "by_model": [
            {
                "model": m,
                "requests": int(c),
                "tokens_out": int(to),
                "avg_tps": round(float(tps), 2),
            }
            for m, c, to, tps in by_model_res.all()
        ],
    }


@router.get("/audit-logs")
async def list_audit_logs(
    limit: int = 100,
    _admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    res = await db.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(min(500, limit)))
    return [
        {
            "id": a.id,
            "actor_user_id": a.actor_user_id,
            "action": a.action,
            "target_type": a.target_type,
            "target_id": a.target_id,
            "details": a.details_json,
            "ip_address": a.ip_address,
            "created_at": a.created_at.isoformat(),
        }
        for a in res.scalars().all()
    ]


@router.post("/copilot/propose")
async def copilot_propose(
    body: CopilotProposeRequest,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await propose_copilot_changes(db, admin.id, body.instruction)


@router.post("/copilot/execute")
async def copilot_execute(
    body: CopilotExecuteRequest,
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    try:
        return await execute_copilot_proposal(
            db,
            admin.id,
            body.proposal_id,
            ip_address=request.client.host if request.client else None,
        )
    except (ValueError, PermissionError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/backup")
async def trigger_backup(
    request: Request,
    admin: User = Depends(require_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    from app.backend.config import get_settings
    from scripts.backup import create_backup

    archive = create_backup(get_settings().data_path)
    _audit(db, admin, "admin.backup.create", "system", archive.name, {"size": archive.stat().st_size}, request)
    await db.commit()
    return {"ok": True, "filename": archive.name, "size_bytes": archive.stat().st_size}
