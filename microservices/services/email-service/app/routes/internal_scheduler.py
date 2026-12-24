"""Internal scheduler operations on email-service-owned delivery logs."""
import hmac
from datetime import datetime, timedelta, timezone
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


def _due_meet_start_notice_query(now: datetime, max_retries: int) -> Dict[str, Any]:
    # Keep the scheduler's tolerant two-minute selection window.
    window_start = now + timedelta(minutes=9)
    window_end = now + timedelta(minutes=11)
    return {
        "interview_scheduled": True,
        "direction": "outbound",
        "mail_type": "mail4",
        "meet_start_notice_sent": {"$ne": True},
        "reschedule_requested": {"$ne": True},
        "$and": [
            {"$or": [
                {"interview_link": {"$exists": True, "$nin": ["", None]}},
                {"meet_link": {"$exists": True, "$nin": ["", None]}},
            ]},
            {"$or": [
                {"meet_start_notice_retry_count": {"$exists": False}},
                {"meet_start_notice_retry_count": {"$lt": max_retries}},
            ]},
            {"$or": [
                {"meet_start_notice_retry_after": {"$exists": False}},
                {"meet_start_notice_retry_after": None},
                {"meet_start_notice_retry_after": {"$lte": now}},
            ]},
            {"$or": [
                {"interview_at": {"$lte": window_end, "$gte": window_start}},
                {"interview_at": {"$gte": now, "$lt": window_start}, "$or": [
                    {"meet_start_notice_retry_after": {"$exists": False}},
                    {"meet_start_notice_retry_after": None},
                    {"meet_start_notice_retry_after": {"$lte": now}},
                ]},
            ]},
        ],
    }


def _due_no_show_notice_query(now: datetime, due_before: datetime, oldest_after: datetime) -> Dict[str, Any]:
    return {
        "direction": "outbound",
        "mail_type": "mail4",
        "status": "sent",
        "interview_scheduled": True,
        "reschedule_requested": {"$ne": True},
        "no_show_check_completed": {"$ne": True},
        "interview_at": {"$lte": due_before, "$gte": oldest_after},
        "meet_bot_status": {"$in": ["joined", "completed"]},
        "meet_attendance_source": "meet_bot_visible_participants",
        "meet_participant_view_available": True,
        "meet_attendance_observed_at": {"$exists": True},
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
    claim_id = str(payload.get("claim_id") or "").strip()
    if not email_id or not claim_id:
        raise HTTPException(422, "email_id and claim_id are required")
    now = _parse_datetime(payload.get("now"), "now")
    interview_at = _parse_datetime(payload.get("interview_at"), "interview_at")
    query = _due_reminder_query(
        now,
        _parse_datetime(payload.get("window_end"), "window_end"),
        _parse_datetime(payload.get("stale_before"), "stale_before"),
    )
    claimed = await db["email_logs"].find_one_and_update(
        {**query, "email_id": email_id, "interview_at": interview_at},
        {"$set": {
            "whatsapp_reminder_status": "sending",
            "whatsapp_reminder_claimed_at": now,
            "whatsapp_reminder_claim_id": claim_id,
            "updated_at": now,
        }},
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
    claim_id = str(payload.get("claim_id") or "").strip()
    status = str(payload.get("status") or "").strip().lower()
    if not email_id or not claim_id or status not in {"sent", "failed"}:
        raise HTTPException(422, "email_id, claim_id and a sent/failed status are required")
    interview_at = _parse_datetime(payload.get("interview_at"), "interview_at")
    now = _parse_datetime(payload.get("now"), "now")
    result = await db["email_logs"].update_one(
        {"email_id": email_id, "interview_at": interview_at, "whatsapp_reminder_claim_id": claim_id},
        {"$set": {
            "whatsapp_reminder_status": status,
            "whatsapp_reminder_sent_at": now if status == "sent" else None,
            "updated_at": now,
        }, "$unset": {"whatsapp_reminder_claim_id": "", "whatsapp_reminder_claimed_at": ""}},
    )
    return {"updated": bool(result.matched_count)}


@router.get("/meet-start-notices/due")
async def due_meet_start_notices(
    now: str,
    max_retries: int = Query(default=3, ge=1, le=20),
    limit: int = Query(default=100, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    current = _parse_datetime(now, "now")
    query = _due_meet_start_notice_query(current, max_retries)
    items = await db["email_logs"].find(query, {"_id": 0}).limit(limit).to_list(length=limit)
    return {"items": items}


@router.post("/meet-start-notices/claim")
async def claim_meet_start_notice(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    email_id = str(payload.get("email_id") or "").strip()
    claim_id = str(payload.get("claim_id") or "").strip()
    if not email_id or not claim_id:
        raise HTTPException(422, "email_id and claim_id are required")
    now = _parse_datetime(payload.get("now"), "now")
    interview_at = _parse_datetime(payload.get("interview_at"), "interview_at")
    stale_before = _parse_datetime(payload.get("stale_before"), "stale_before")
    max_retries = int(payload.get("max_retries", 3))
    if not 1 <= max_retries <= 20:
        raise HTTPException(422, "max_retries is out of range")
    query = _due_meet_start_notice_query(now, max_retries)
    claimed = await db["email_logs"].find_one_and_update(
        {**query, "email_id": email_id, "interview_at": interview_at, "$or": [
            {"meet_start_notice_claimed": {"$ne": True}},
            {"meet_start_notice_claimed_at": {"$lte": stale_before}},
            {"meet_start_notice_claimed_at": {"$exists": False}},
        ]},
        {"$set": {
            "meet_start_notice_claimed": True,
            "meet_start_notice_claimed_at": now,
            "meet_start_notice_claim_id": claim_id,
        }},
        projection={"_id": 0, "email_id": 1},
    )
    return {"claimed": bool(claimed)}


@router.post("/meet-start-notices/complete")
async def complete_meet_start_notice(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    email_id = str(payload.get("email_id") or "").strip()
    claim_id = str(payload.get("claim_id") or "").strip()
    if not email_id or not claim_id or not isinstance(payload.get("success"), bool):
        raise HTTPException(422, "email_id, claim_id and success are required")
    now = _parse_datetime(payload.get("now"), "now")
    retry_count = payload.get("retry_count")
    if not isinstance(retry_count, int) or not 0 <= retry_count <= 20:
        raise HTTPException(422, "retry_count is out of range")
    retry_after_raw = payload.get("retry_after")
    retry_after = _parse_datetime(retry_after_raw, "retry_after") if retry_after_raw else None
    error = str(payload.get("error") or "")[:300]
    result = await db["email_logs"].update_one(
        {"email_id": email_id, "meet_start_notice_claim_id": claim_id},
        {"$set": {
            "meet_start_notice_sent": payload["success"],
            "meet_start_notice_sent_at": now if payload["success"] else None,
            "meet_start_notice_error": error,
            "meet_start_notice_retry_count": retry_count,
            "meet_start_notice_retry_after": retry_after,
            "updated_at": now,
        }, "$unset": {
            "meet_start_notice_claimed": "",
            "meet_start_notice_claimed_at": "",
            "meet_start_notice_claim_id": "",
        }},
    )
    return {"updated": bool(result.matched_count)}


@router.get("/no-show-notices/due")
async def due_no_show_notices(
    now: str,
    due_before: str,
    oldest_after: str,
    limit: int = Query(default=100, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    query = _due_no_show_notice_query(
        _parse_datetime(now, "now"),
        _parse_datetime(due_before, "due_before"),
        _parse_datetime(oldest_after, "oldest_after"),
    )
    items = await db["email_logs"].find(query, {"_id": 0}).limit(limit).to_list(length=limit)
    return {"items": items}


@router.post("/no-show-notices/claim")
async def claim_no_show_notice(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    email_id = str(payload.get("email_id") or "").strip()
    claim_id = str(payload.get("claim_id") or "").strip()
    if not email_id or not claim_id:
        raise HTTPException(422, "email_id and claim_id are required")
    now = _parse_datetime(payload.get("now"), "now")
    due_before = _parse_datetime(payload.get("due_before"), "due_before")
    oldest_after = _parse_datetime(payload.get("oldest_after"), "oldest_after")
    stale_before = _parse_datetime(payload.get("stale_before"), "stale_before")
    query = _due_no_show_notice_query(now, due_before, oldest_after)
    claimed = await db["email_logs"].find_one_and_update(
        {**query, "email_id": email_id, "$or": [
            {"no_show_check_claimed": {"$ne": True}},
            {"no_show_check_claimed_at": {"$lte": stale_before}},
            {"no_show_check_claimed_at": {"$exists": False}},
        ]},
        {"$set": {
            "no_show_check_claimed": True,
            "no_show_check_claimed_at": now,
            "no_show_check_claim_id": claim_id,
        }},
        projection={"_id": 0, "no_show_notice_attempts": 1},
    )
    return {"claimed": bool(claimed), "no_show_notice_attempts": int((claimed or {}).get("no_show_notice_attempts") or 0)}


@router.post("/no-show-notices/complete")
async def complete_no_show_notice(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    email_id = str(payload.get("email_id") or "").strip()
    claim_id = str(payload.get("claim_id") or "").strip()
    if not email_id:
        raise HTTPException(422, "email_id is required")
    updates = payload.get("updates")
    if not isinstance(updates, dict) or not updates:
        raise HTTPException(422, "No-show outcome updates are required")
    allowed = {
        "no_show_check_completed", "no_show_check_completed_at", "no_show_check_result",
        "no_show_unverifiable_roles", "no_show_notice_attempts", "no_show_notice_roles",
        "followup_suppressed", "followup_suppressed_at", "updated_at",
    }
    if set(updates) - allowed:
        raise HTTPException(422, "No-show outcome contains unsupported fields")
    result_key = updates.get("no_show_check_result")
    if result_key and result_key not in {
        "interview_completed", "attendance_unverifiable", "both_joined",
        "client_missing_trainer_joined", "trainer_no_show_notice_sent",
        "notice_send_failed", "notice_send_failed_max_attempts",
    }:
        raise HTTPException(422, "No-show result is invalid")
    now = _parse_datetime(payload.get("now"), "now")
    updates = dict(updates)
    for key in ("no_show_check_completed_at", "followup_suppressed_at"):
        if key in updates and updates[key] is not None:
            updates[key] = _parse_datetime(updates[key], key)
    if "no_show_notice_attempts" in updates and not isinstance(updates["no_show_notice_attempts"], int):
        raise HTTPException(422, "No-show attempt count must be an integer")
    for key in ("no_show_unverifiable_roles", "no_show_notice_roles"):
        if key in updates and (not isinstance(updates[key], list) or any(not isinstance(role, str) for role in updates[key])):
            raise HTTPException(422, f"{key} must be a list of role names")
    updates["updated_at"] = now
    selector = {"email_id": email_id}
    if claim_id:
        selector["no_show_check_claim_id"] = claim_id
    result = await db["email_logs"].update_one(
        selector,
        {"$set": updates, "$unset": {
            "no_show_check_claimed": "",
            "no_show_check_claimed_at": "",
            "no_show_check_claim_id": "",
        }} if claim_id else {"$set": updates},
    )
    return {"updated": bool(result.matched_count)}


@router.post("/no-show-notices/suppress-followups")
async def suppress_no_show_followups(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    requirement_id = str(payload.get("requirement_id") or "").strip()
    trainer_id = str(payload.get("trainer_id") or "").strip()
    if not requirement_id or not trainer_id:
        raise HTTPException(422, "Requirement and trainer IDs are required")
    now = _parse_datetime(payload.get("now"), "now")
    result = await db["email_logs"].update_many(
        {"requirement_id": requirement_id, "trainer_id": trainer_id,
         "mail_type": {"$in": ["mail1", "mail1_reminder", "mail2_reminder"]}},
        {"$set": {"followup_suppressed": True, "followup_suppressed_at": now}},
    )
    return {"updated_count": int(result.modified_count)}


def _due_toc_correction_query(recent_cutoff: datetime, retry_before: datetime) -> Dict[str, Any]:
    missing_toc_attachment = {
        "$or": [
            {"attachment_names": {"$exists": False}},
            {"attachment_names": {"$not": {"$elemMatch": {"$regex": "toc", "$options": "i"}}}},
        ]
    }
    return {
        "direction": "outbound",
        "status": "sent",
        "mail_type": {"$in": ["mail1", "first"]},
        "sent_at": {"$gte": recent_cutoff},
        "requirement_id": {"$exists": True, "$nin": [None, ""]},
        "trainer_id": {"$exists": True, "$nin": [None, ""]},
        "toc_correction_status": {"$nin": ["sent", "needs_email"]},
        "$and": [
            missing_toc_attachment,
            {"$or": [
                {"toc_correction_attempted_at": {"$exists": False}},
                {"toc_correction_attempted_at": {"$lte": retry_before}},
            ]},
        ],
    }


@router.get("/toc-corrections/due")
async def due_toc_corrections(
    recent_cutoff: str,
    retry_before: str,
    limit: int = Query(default=25, ge=1, le=100),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    query = _due_toc_correction_query(
        _parse_datetime(recent_cutoff, "recent_cutoff"),
        _parse_datetime(retry_before, "retry_before"),
    )
    cursor = db["email_logs"].find(
        query, {"_id": 0, "email_id": 1, "requirement_id": 1, "trainer_id": 1},
    ).sort("sent_at", 1).limit(limit)
    return {"items": [item async for item in cursor]}


@router.post("/toc-corrections/claim")
async def claim_toc_correction(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    email_id = str(payload.get("email_id") or "").strip()
    claim_id = str(payload.get("claim_id") or "").strip()
    if not email_id or not claim_id:
        raise HTTPException(422, "email_id and claim_id are required")
    now = _parse_datetime(payload.get("now"), "now")
    recent_cutoff = _parse_datetime(payload.get("recent_cutoff"), "recent_cutoff")
    retry_before = _parse_datetime(payload.get("retry_before"), "retry_before")
    claimed = await db["email_logs"].find_one_and_update(
        {**_due_toc_correction_query(recent_cutoff, retry_before), "email_id": email_id},
        {"$set": {
            "toc_correction_attempted_at": now,
            "toc_correction_status": "processing",
            "toc_correction_claim_id": claim_id,
        }},
        projection={"_id": 0, "email_id": 1},
    )
    return {"claimed": bool(claimed)}


@router.post("/toc-corrections/complete")
async def complete_toc_correction(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    email_id = str(payload.get("email_id") or "").strip()
    claim_id = str(payload.get("claim_id") or "").strip()
    status = str(payload.get("status") or "").strip()
    if not email_id or not claim_id or status not in {"sent", "quality_review", "export_failed", "needs_email", "failed"}:
        raise HTTPException(422, "Valid email, claim and ToC correction status are required")
    now = _parse_datetime(payload.get("now"), "now")
    result = await db["email_logs"].update_one(
        {"email_id": email_id, "toc_correction_claim_id": claim_id},
        {"$set": {
            "toc_correction_status": status,
            "toc_correction_email_id": str(payload.get("toc_correction_email_id") or ""),
            "toc_correction_last_error": str(payload.get("error") or "")[:1000],
            "toc_correction_updated_at": now,
            "updated_at": now,
        }, "$unset": {"toc_correction_claim_id": ""}},
    )
    return {"updated": bool(result.matched_count)}


def _followup_query(stage: str, cutoff: datetime, oldest_after: datetime, stale_before: datetime) -> Dict[str, Any]:
    if stage == "first":
        return {
            "mail_type": "mail1",
            "direction": "outbound",
            "status": "sent",
            "replied": {"$ne": True},
            "reply_received": {"$ne": True},
            "reminder_sent": {"$ne": True},
            "followup_suppressed": {"$ne": True},
            "sent_at": {"$lte": cutoff, "$gte": oldest_after},
            "$or": [
                {"reminder_claimed": {"$ne": True}},
                {"reminder_claimed_at": {"$lte": stale_before}},
                {"reminder_claimed_at": {"$exists": False}},
            ],
        }
    if stage == "second":
        return {
            "mail_type": "mail1_reminder",
            "direction": "outbound",
            "status": "sent",
            "replied": {"$ne": True},
            "reply_received": {"$ne": True},
            "followup2_sent": {"$ne": True},
            "followup_suppressed": {"$ne": True},
            "sent_at": {"$lte": cutoff, "$gte": oldest_after},
            "$or": [
                {"followup2_claimed": {"$ne": True}},
                {"followup2_claimed_at": {"$lte": stale_before}},
                {"followup2_claimed_at": {"$exists": False}},
            ],
        }
    raise HTTPException(422, "Follow-up stage must be first or second")


@router.get("/trainer-followups/due")
async def due_trainer_followups(
    stage: str,
    cutoff: str,
    oldest_after: str,
    stale_before: str,
    limit: int = Query(default=200, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    query = _followup_query(
        stage,
        _parse_datetime(cutoff, "cutoff"),
        _parse_datetime(oldest_after, "oldest_after"),
        _parse_datetime(stale_before, "stale_before"),
    )
    items = await db["email_logs"].find(query, {"_id": 0}).limit(limit).to_list(length=limit)
    return {"items": items}


@router.post("/trainer-followups/claim")
async def claim_trainer_followup(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    stage = str(payload.get("stage") or "")
    email_id = str(payload.get("email_id") or "").strip()
    claim_id = str(payload.get("claim_id") or "").strip()
    if not email_id or not claim_id:
        raise HTTPException(422, "email_id and claim_id are required")
    now = _parse_datetime(payload.get("now"), "now")
    cutoff = _parse_datetime(payload.get("cutoff"), "cutoff")
    oldest_after = _parse_datetime(payload.get("oldest_after"), "oldest_after")
    stale_before = _parse_datetime(payload.get("stale_before"), "stale_before")
    query = {**_followup_query(stage, cutoff, oldest_after, stale_before), "email_id": email_id}
    if stage == "first":
        claim_fields = {"reminder_claimed": True, "reminder_claimed_at": now, "reminder_claim_id": claim_id}
    elif stage == "second":
        claim_fields = {"followup2_claimed": True, "followup2_claimed_at": now, "followup2_claim_id": claim_id}
    else:
        raise HTTPException(422, "Follow-up stage must be first or second")
    claimed = await db["email_logs"].find_one_and_update(
        query, {"$set": claim_fields}, projection={"_id": 0, "email_id": 1},
    )
    return {"claimed": bool(claimed)}


@router.post("/trainer-followups/complete")
async def complete_trainer_followup(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    stage = str(payload.get("stage") or "")
    email_id = str(payload.get("email_id") or "").strip()
    claim_id = str(payload.get("claim_id") or "").strip()
    if not email_id or not claim_id or stage not in {"first", "second"}:
        raise HTTPException(422, "Valid stage, email_id and claim_id are required")
    if not isinstance(payload.get("success"), bool):
        raise HTTPException(422, "success must be boolean")
    now = _parse_datetime(payload.get("now"), "now")
    if stage == "first":
        selector = {"email_id": email_id, "reminder_claim_id": claim_id}
        updates = {
            "reminder_sent": payload["success"],
            "reminder_sent_at": now if payload["success"] else None,
            "updated_at": now,
        }
        unsets = {"reminder_claimed": "", "reminder_claimed_at": "", "reminder_claim_id": ""}
    else:
        selector = {"email_id": email_id, "followup2_claim_id": claim_id}
        updates = {
            "followup2_sent": payload["success"],
            "followup2_sent_at": now if payload["success"] else None,
            "updated_at": now,
        }
        unsets = {"followup2_claimed": "", "followup2_claimed_at": "", "followup2_claim_id": ""}
    result = await db["email_logs"].update_one(selector, {"$set": updates, "$unset": unsets})
    return {"updated": bool(result.matched_count)}


@router.get("/trainer-followups/original-reply")
async def trainer_followup_original_reply(
    requirement_id: str,
    recipient: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    requirement_id = requirement_id.strip()
    recipient = recipient.strip()
    if not requirement_id or not recipient:
        raise HTTPException(422, "Requirement and recipient are required")
    same_recipient = {"$or": [{"recipient": recipient}, {"trainer_email": recipient}, {"to_email": recipient}]}
    document = await db["email_logs"].find_one(
        {"requirement_id": requirement_id, "mail_type": "mail1", "$and": [
            {"$or": [{"replied": True}, {"reply_received": True}]}, same_recipient,
        ]}, {"_id": 0, "email_id": 1},
    )
    return {"replied": bool(document)}


@router.get("/trainer-followups/original-trainer")
async def trainer_followup_original_trainer(
    requirement_id: str,
    recipient: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    requirement_id = requirement_id.strip()
    recipient = recipient.strip()
    if not requirement_id or not recipient:
        raise HTTPException(422, "Requirement and recipient are required")
    same_recipient = {"$or": [{"recipient": recipient}, {"trainer_email": recipient}, {"to_email": recipient}]}
    document = await db["email_logs"].find_one(
        {"requirement_id": requirement_id, "mail_type": "mail1", "status": "sent", **same_recipient},
        {"_id": 0, "trainer_id": 1, "trainer_name": 1},
    ) or {}
    return {"trainer_id": document.get("trainer_id") or "", "trainer_name": document.get("trainer_name") or ""}
