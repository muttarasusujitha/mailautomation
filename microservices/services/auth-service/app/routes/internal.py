"""Private account-data API for other TrainerSync services."""
import secrets
from datetime import datetime
from typing import Any, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from app.database import get_auth_db

router = APIRouter()

ACCOUNT_FIELDS = {
    "name", "email", "role", "status", "company", "phone", "registration_domain",
    "client_email_verified", "client_email_verified_at", "client_email_code_hash",
    "client_email_code_expires_at", "client_email_code_sent_at", "client_email_code_attempts",
    "client_subscription_status", "client_subscription_started_at", "client_subscription_expires_at",
    "client_subscription_payment_id", "client_subscription_amount",
    "trainer_membership_status", "trainer_membership_paid_at", "trainer_membership_payment_id",
    "trainer_membership_amount", "trainer_priority", "updated_at",
}
PRIVATE_FIELDS = {"password_hash", "reset_hash", "reset_expires_at"}
INCREMENT_FIELDS = {"client_email_code_attempts"}


def _merge_settings_docs(legacy: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    merged = dict(legacy)
    for key, value in current.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


def require_internal_token(x_internal_service_token: Optional[str] = Header(None)) -> None:
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not x_internal_service_token or not secrets.compare_digest(expected, x_internal_service_token):
        raise HTTPException(status_code=403, detail="Forbidden: invalid internal token")


class AccountPatch(BaseModel):
    set: dict[str, Any] = Field(default_factory=dict)
    inc: dict[str, int] = Field(default_factory=dict)
    unset: list[str] = Field(default_factory=list)
    expected: dict[str, Any] = Field(default_factory=dict)


def _public_account(user: dict) -> dict:
    return {key: value for key, value in user.items() if key not in PRIVATE_FIELDS and key != "_id"}


@router.get("/users/{user_id}", dependencies=[Depends(require_internal_token)])
async def get_account(user_id: str, db=Depends(get_auth_db)):
    user = await db["auth_users"].find_one({"user_id": user_id})
    if not user:
        raise HTTPException(404, "Account not found")
    return _public_account(user)


@router.patch("/users/{user_id}", dependencies=[Depends(require_internal_token)])
async def patch_account(user_id: str, payload: AccountPatch, db=Depends(get_auth_db)):
    if set(payload.set) - ACCOUNT_FIELDS or set(payload.inc) - INCREMENT_FIELDS or set(payload.unset) - ACCOUNT_FIELDS:
        raise HTTPException(400, "Unsupported account fields")
    if set(payload.expected) - ACCOUNT_FIELDS:
        raise HTTPException(400, "Unsupported account conditions")
    update: dict[str, Any] = {}
    if payload.set:
        update["$set"] = payload.set
    if payload.inc:
        update["$inc"] = payload.inc
    if payload.unset:
        update["$unset"] = {field: "" for field in payload.unset}
    if not update:
        raise HTTPException(400, "Account update is empty")
    query = {"user_id": user_id, **payload.expected}
    result = await db["auth_users"].update_one(query, update)
    if not result.matched_count:
        raise HTTPException(409, "Account update precondition failed")
    user = await db["auth_users"].find_one({"user_id": user_id})
    return _public_account(user)


@router.get("/scheduler-settings", dependencies=[Depends(require_internal_token)])
async def get_scheduler_settings(db=Depends(get_auth_db)):
    """Expose only scheduler switches; keep admin_settings owned by auth-service."""
    doc = await db["admin_settings"].find_one(
        {"settings_id": "default"}, {"_id": 0, "pipeline": 1, "schedulerCfg": 1}
    ) or {}
    pipeline = doc.get("pipeline") or {}
    scheduler_cfg = doc.get("schedulerCfg") or {}
    retry_values = (
        pipeline.get("autoRetry"),
        scheduler_cfg.get("auto_retry_enabled"),
        scheduler_cfg.get("autoRetryEnabled"),
        scheduler_cfg.get("followupEnabled"),
    )
    auto_send_value = pipeline.get("autoSend")
    return {
        "followups_enabled": all(_scheduler_bool(value, True) for value in retry_values),
        "mail1_auto_send_enabled": _scheduler_bool(auto_send_value, False),
    }


@router.get("/admin-settings/{section}", dependencies=[Depends(require_internal_token)])
async def get_internal_admin_settings_section(section: str, db=Depends(get_auth_db)):
    """Return one explicitly requested admin configuration section to a service."""
    allowed_sections = {"offlineOperations", "emailCfg", "twilioCfg", "teamsDirectCfg", "teamsCfg"}
    if section not in allowed_sections:
        raise HTTPException(404, "Admin settings section not found")
    current = await db["admin_settings"].find_one(
        {"settings_id": "default"}, {"_id": 0, section: 1},
    ) or {}
    legacy = await db["admin_settings"].find_one(
        {"_id": "default"}, {"_id": 0, section: 1},
    ) or {}
    value = _merge_settings_docs(legacy, current).get(section)
    return {section: value if isinstance(value, dict) else {}}


@router.get("/admin-settings", dependencies=[Depends(require_internal_token)])
async def get_internal_admin_settings(db=Depends(get_auth_db)):
    """Return merged global settings to trusted backend services only."""
    legacy = await db["admin_settings"].find_one({"_id": "default"}, {"_id": 0}) or {}
    current = await db["admin_settings"].find_one({"settings_id": "default"}, {"_id": 0}) or {}
    merged = _merge_settings_docs(legacy, current)
    merged.pop("settings_id", None)
    return {"settings": merged}


@router.patch("/admin-settings/scheduler", dependencies=[Depends(require_internal_token)])
async def patch_internal_scheduler_settings(payload: dict[str, Any], db=Depends(get_auth_db)):
    mapping = {
        "inbox_poll_interval_minutes": "schedulerCfg.inboxPollIntervalMinutes",
        "auto_send_enabled": "schedulerCfg.autoSendEnabled",
        "auto_send_confidence_threshold": "schedulerCfg.autoSendConfidenceThreshold",
        "followup_days": "schedulerCfg.followupDays",
        "interview_reminder_hours_before": "schedulerCfg.interviewReminderHoursBefore",
        "daily_followup_time_utc": "schedulerCfg.dailyFollowupTimeUtc",
    }
    if set(payload) - set(mapping):
        raise HTTPException(422, "Unsupported scheduler setting")
    now = datetime.utcnow()
    update: dict[str, Any] = {"updated_at": now}
    for key, value in payload.items():
        update[mapping[key]] = value
        if key == "auto_send_enabled":
            update["clientInboxCfg.autoSendEnabled"] = value
            update["autoSendCfg.enabled"] = value
    await db["admin_settings"].update_one(
        {"settings_id": "default"},
        {"$set": update, "$setOnInsert": {"settings_id": "default", "created_at": now}},
        upsert=True,
    )
    return {"updated": True}


@router.patch("/admin-settings/teams-direct", dependencies=[Depends(require_internal_token)])
async def patch_internal_teams_direct_settings(payload: dict[str, Any], db=Depends(get_auth_db)):
    allowed = {"accessToken", "refreshToken", "tokenUpdatedAt"}
    if not payload or set(payload) - allowed:
        raise HTTPException(422, "Unsupported Teams Direct settings")
    update = {f"teamsDirectCfg.{key}": value for key, value in payload.items()}
    update["updated_at"] = datetime.utcnow()
    await db["admin_settings"].update_one(
        {"settings_id": "default"},
        {"$set": update, "$setOnInsert": {"settings_id": "default", "created_at": datetime.utcnow()}},
        upsert=True,
    )
    return {"updated": True}


def _scheduler_bool(value: Any, default: bool) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in {"0", "false", "no", "off", "disabled"}
