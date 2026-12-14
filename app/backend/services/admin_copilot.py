from __future__ import annotations

import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.backend.models import AuditLog, LLMSettingsVersion, Role, SystemSetting
from app.backend.providers.manager import provider_manager

# In-memory store for short-lived Admin Copilot proposals (requires explicit admin confirmation)
_PENDING_PROPOSALS: dict[str, dict[str, Any]] = {}


def _to_ascii_digits(text: str) -> str:
    persian = "۰۱۲۳۴۵۶۷۸۹"
    arabic = "٠١٢٣٤٥٦٧٨٩"
    trans = {ord(p): str(i) for i, p in enumerate(persian)}
    trans.update({ord(a): str(i) for i, a in enumerate(arabic)})
    return text.translate(trans)


def parse_admin_instruction(instruction: str) -> list[dict[str, Any]]:
    """
    Parse natural-language bilingual (Persian/English) admin instructions into concrete atomic actions.
    """
    norm = _to_ascii_digits(instruction.strip())
    low = norm.lower()
    actions: list[dict[str, Any]] = []

    # 1. Quota / Role daily message limit changes
    # e.g. "سهمیه سطح ۲ را ۲۰ کن" or "set level2 daily limit to 20"
    if any(k in low for k in ("سهمیه", "محدودیت", "quota", "limit", "پیام", "message")):
        target_role = None
        if any(k in low for k in ("level2", "level 2", "سطح 2", "سطح ۲", "کاربر سطح ۲")):
            target_role = "level2"
        elif any(k in low for k in ("default", "level1", "level 1", "سطح 1", "سطح ۱", "عادی")):
            target_role = "default"
        stripped_roles = re.sub(r"(?:level\s*\d+|سطح\s*\d+)", " ", low)
        quota_num_match = re.search(r"(\d+)", stripped_roles)
        if target_role and quota_num_match:
            new_limit = int(quota_num_match.group(1))
            actions.append(
                {
                    "kind": "update_role_quota",
                    "role_name": target_role,
                    "daily_message_limit": new_limit,
                    "description_fa": f"تغییر سقف پیام روزانه نقش «{target_role}» به {new_limit}",
                    "description_en": f"Set daily message limit of role '{target_role}' to {new_limit}",
                }
            )

    # 2. Temperature change
    temp_match = re.search(r"(?:temperature|temp|دما|حرارت)\D{0,15}([01](?:\.\d+)?)", low)
    if temp_match:
        temp_val = round(min(2.0, max(0.0, float(temp_match.group(1)))), 2)
        actions.append(
            {
                "kind": "update_llm_setting",
                "field": "temperature",
                "value": temp_val,
                "description_fa": f"تغییر temperature به {temp_val}",
                "description_en": f"Set temperature to {temp_val}",
            }
        )

    # 3. Default model change
    model_match = re.search(
        r"(?:مدل(?:\s+پیش‌?فرض)?\s+(?:را\s+)?(?:روی|به)|default\s+model\s+(?:to\s+)?|model\s+(?:to|=)\s+)([A-Za-z0-9._:/-]+)",
        norm,
        re.IGNORECASE,
    )
    if model_match:
        model_name = model_match.group(1).strip(" .،,")
        actions.append(
            {
                "kind": "update_llm_setting",
                "field": "default_model",
                "value": model_name,
                "description_fa": f"تغییر مدل پیش‌فرض به {model_name}",
                "description_en": f"Set default model to {model_name}",
            }
        )

    # 4. Registration mode
    if any(k in low for k in ("ثبت‌نام", "ثبت نام", "registration", "signup", "invite")):
        if any(k in low for k in ("دعوت", "invite")):
            actions.append(
                {
                    "kind": "update_system_setting",
                    "key": "registration_mode",
                    "value": "invite_only",
                    "description_fa": "تغییر وضعیت ثبت‌نام به «فقط با کد دعوت»",
                    "description_en": "Set registration mode to 'invite_only'",
                }
            )
        elif any(k in low for k in ("ببند", "بسته", "غیرفعال", "close", "disable")):
            actions.append(
                {
                    "kind": "update_system_setting",
                    "key": "registration_mode",
                    "value": "closed",
                    "description_fa": "بستن ثبت‌نام کاربران جدید",
                    "description_en": "Set registration mode to 'closed'",
                }
            )
        elif any(k in low for k in ("باز", "آزاد", "open")):
            actions.append(
                {
                    "kind": "update_system_setting",
                    "key": "registration_mode",
                    "value": "open",
                    "description_fa": "باز کردن ثبت‌نام آزاد",
                    "description_en": "Set registration mode to 'open'",
                }
            )

    # 5. Timezone
    if "tehran" in low or "تهران" in low:
        actions.append(
            {
                "kind": "update_system_setting",
                "key": "timezone",
                "value": "Asia/Tehran",
                "description_fa": "تنظیم منطقه زمانی روی Asia/Tehran",
                "description_en": "Set timezone to Asia/Tehran",
            }
        )
    elif "utc" in low:
        actions.append(
            {
                "kind": "update_system_setting",
                "key": "timezone",
                "value": "UTC",
                "description_fa": "تنظیم منطقه زمانی روی UTC",
                "description_en": "Set timezone to UTC",
            }
        )

    return actions


async def propose_copilot_changes(
    db: AsyncSession,
    admin_user_id: int,
    instruction: str,
) -> dict[str, Any]:
    actions = parse_admin_instruction(instruction)
    if not actions:
        return {
            "proposal_id": None,
            "understood": False,
            "actions": [],
            "message": (
                "دستور مشخصی برای تغییر تنظیمات تشخیص داده نشد. مثال: "
                "«سهمیه سطح ۲ را ۲۰ کن و مدل را روی qwen2.5:7b بگذار»"
            ),
        }

    # Build before/after diff preview
    live_cfg = await provider_manager.get_live_llm_settings(db)
    diff: list[dict[str, Any]] = []
    for act in actions:
        if act["kind"] == "update_role_quota":
            r_res = await db.execute(select(Role).where(Role.name == act["role_name"]))
            role = r_res.scalar_one_or_none()
            diff.append(
                {
                    "target": f"role:{act['role_name']}.daily_message_limit",
                    "before": role.daily_message_limit if role else None,
                    "after": act["daily_message_limit"],
                    "description_fa": act["description_fa"],
                    "description_en": act["description_en"],
                }
            )
        elif act["kind"] == "update_llm_setting":
            diff.append(
                {
                    "target": f"llm_settings.{act['field']}",
                    "before": live_cfg.get(act["field"]),
                    "after": act["value"],
                    "description_fa": act["description_fa"],
                    "description_en": act["description_en"],
                }
            )
        elif act["kind"] == "update_system_setting":
            s_res = await db.execute(select(SystemSetting).where(SystemSetting.key == act["key"]))
            row = s_res.scalar_one_or_none()
            diff.append(
                {
                    "target": f"system.{act['key']}",
                    "before": row.value_json if row else None,
                    "after": act["value"],
                    "description_fa": act["description_fa"],
                    "description_en": act["description_en"],
                }
            )

    proposal_id = secrets.token_urlsafe(16)
    _PENDING_PROPOSALS[proposal_id] = {
        "admin_user_id": admin_user_id,
        "instruction": instruction,
        "actions": actions,
        "diff": diff,
        "expires_at": datetime.now(UTC) + timedelta(minutes=15),
    }

    return {
        "proposal_id": proposal_id,
        "understood": True,
        "actions": actions,
        "diff": diff,
        "requires_confirmation": True,
    }


async def execute_copilot_proposal(
    db: AsyncSession,
    admin_user_id: int,
    proposal_id: str,
    ip_address: str | None = None,
) -> dict[str, Any]:
    proposal = _PENDING_PROPOSALS.pop(proposal_id, None)
    if not proposal:
        raise ValueError("Proposal not found or already executed/expired")
    if proposal["admin_user_id"] != admin_user_id:
        raise PermissionError("Proposal belongs to a different admin user")
    if datetime.now(UTC) > proposal["expires_at"]:
        raise ValueError("Proposal expired")

    llm_updates: dict[str, Any] = {}
    applied: list[dict[str, Any]] = []

    for act in proposal["actions"]:
        if act["kind"] == "update_role_quota":
            r_res = await db.execute(select(Role).where(Role.name == act["role_name"]))
            role = r_res.scalar_one_or_none()
            if role:
                role.daily_message_limit = int(act["daily_message_limit"])
                applied.append(act)
        elif act["kind"] == "update_llm_setting":
            llm_updates[act["field"]] = act["value"]
            applied.append(act)
        elif act["kind"] == "update_system_setting":
            s_res = await db.execute(select(SystemSetting).where(SystemSetting.key == act["key"]))
            row = s_res.scalar_one_or_none()
            if row:
                row.value_json = act["value"]
            else:
                db.add(SystemSetting(key=act["key"], value_json=act["value"]))
            applied.append(act)

    if llm_updates:
        cur_cfg = await provider_manager.get_live_llm_settings(db)
        cur_cfg.update(llm_updates)
        ver_res = await db.execute(select(LLMSettingsVersion).order_by(LLMSettingsVersion.version_num.desc()))
        latest = ver_res.scalars().first()
        next_num = (latest.version_num + 1) if latest else 1
        all_active = await db.execute(select(LLMSettingsVersion).where(LLMSettingsVersion.is_active.is_(True)))
        for v in all_active.scalars().all():
            v.is_active = False
        db.add(
            LLMSettingsVersion(
                version_num=next_num,
                config_json=cur_cfg,
                summary=f"Admin Copilot: {proposal['instruction'][:120]}",
                created_by=admin_user_id,
                is_active=True,
            )
        )

    db.add(
        AuditLog(
            actor_user_id=admin_user_id,
            action="admin_copilot.execute",
            target_type="system",
            target_id=proposal_id,
            details_json={"instruction": proposal["instruction"], "diff": proposal["diff"]},
            ip_address=ip_address,
        )
    )
    await db.commit()
    return {"ok": True, "applied": applied, "diff": proposal["diff"]}
