"""Internal scheduler operations on email-service-owned delivery logs."""
import hmac
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.config import get_settings
from shared.database.service import get_db

router = APIRouter()


def _internal_authorized(token: str | None) -> bool:
    settings = get_settings()
    return bool(settings.INTERNAL_SERVICE_TOKEN and token and hmac.compare_digest(settings.INTERNAL_SERVICE_TOKEN, token))


def _parse_datetime(value: Any, field: str) -> datetime:
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, f"{field} must be an ISO datetime") from exc


def _due_reminder_query(now: datetime, window_end: datetime, stale_before: datetime) -> Dict[str, Any]:
    return {
        "interview_scheduled": True,
        "$or": [
            {"whatsapp_reminder_status": "pending"},
            {"whatsapp_reminder_status": "sending", "$or": [
                {"whatsapp_reminder_claimed_at": {"$lte": stale_before}},
                {"whatsapp_reminder_claimed_at": {"$exists": False}},
            ]},
        ],
        "interview_at": {"$lte": window_end, "$gte": now},
    }


@router.get("/whatsapp-interview-reminders/due")
async def due_whatsapp_interview_reminders(
    now: str,
    window_end: str,
    stale_before: str,
    limit: int = Query(default=100, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    query = _due_reminder_query(
        _parse_datetime(now, "now"),
        _parse_datetime(window_end, "window_end"),
        _parse_datetime(stale_before, "stale_before"),
    )
    projection = {"_id": 0}
    items = await db["email_logs"].find(query, projection).limit(limit).to_list(length=limit)
    return {"items": items}


@router.post("/whatsapp-interview-reminders/claim")
async def claim_whatsapp_interview_reminder(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    email_id = str(payload.get("email_id") or "").strip()
    if not email_id:
        raise HTTPException(422, "email_id is required")
    now = _parse_datetime(payload.get("now"), "now")
    interview_at = _parse_datetime(payload.get("interview_at"), "interview_at")
    query = _due_reminder_query(
        now,
        _parse_datetime(payload.get("window_end"), "window_end"),
        _parse_datetime(payload.get("stale_before"), "stale_before"),
    )
    claimed = await db["email_logs"].find_one_and_update(
        {**query, "email_id": email_id, "interview_at": interview_at},
        {"$set": {"whatsapp_reminder_status": "sending", "whatsapp_reminder_claimed_at": now, "updated_at": now}},
        projection={"_id": 0, "email_id": 1},
    )
    return {"claimed": bool(claimed)}


@router.post("/whatsapp-interview-reminders/complete")
async def complete_whatsapp_interview_reminder(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    email_id = str(payload.get("email_id") or "").strip()
    status = str(payload.get("status") or "").strip().lower()
    if not email_id or status not in {"sent", "failed"}:
        raise HTTPException(422, "email_id and a sent/failed status are required")
    interview_at = _parse_datetime(payload.get("interview_at"), "interview_at")
    now = _parse_datetime(payload.get("now"), "now")
    result = await db["email_logs"].update_one(
        {"email_id": email_id, "interview_at": interview_at, "whatsapp_reminder_status": "sending"},
        {"$set": {
            "whatsapp_reminder_status": status,
            "whatsapp_reminder_sent_at": now if status == "sent" else None,
            "updated_at": now,
        }},
    )
    return {"updated": bool(result.matched_count)}
