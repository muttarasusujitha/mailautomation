"""Internal scheduler operations on email-service-owned delivery logs."""
import asyncio
import hmac
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from bson import ObjectId
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.config import get_settings
from shared.database.service import get_db
from shared.markdown_archive import markdown_revision

router = APIRouter()


@router.get("/client-leads/unprocessed-count")
async def unprocessed_client_email_count(
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return an aggregate count for LinkedIn discovery without exposing inbox rows."""
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    count = await db["client_emails"].count_documents({"processed": False})
    return {"unprocessed_count": count}


@router.get("/trainer-email-candidates")
async def trainer_email_candidates(
    name: str = Query(..., min_length=2, max_length=120),
    limit: int = Query(default=20, ge=1, le=50),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return inbound sender strings that match a trainer lead's name."""
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    pattern = re.escape(name.strip())
    rows = await db["email_logs"].find(
        {
            "direction": {"$in": ["inbound", "received"]},
            "$or": [
                {field: {"$regex": pattern, "$options": "i"}}
                for field in ("sender", "from_name")
            ],
        },
        {"_id": 0, "sender": 1, "sender_email": 1, "from_email": 1},
    ).sort("created_at", -1).limit(limit).to_list(length=limit)
    return {"items": rows}


@router.get("/markdown-archive/candidates")
async def markdown_archive_candidates(
    after_id: str = Query(default="", max_length=40),
    limit: int = Query(default=100, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    query: Dict[str, Any] = {"$or": [
        {"generated_reply.markdown": {"$exists": True}},
        {"generated_reply.context_markdown": {"$exists": True}},
        {"markdown_outbox": {"$exists": True, "$ne": {}}},
    ]}
    if after_id:
        try:
            query["_id"] = {"$gt": ObjectId(after_id)}
        except Exception as exc:
            raise HTTPException(422, "after_id must be a Mongo object ID") from exc
    projection = {
        "_id": 1,
        "generated_reply.markdown": 1,
        "generated_reply.context_markdown": 1,
        "markdown_outbox": 1,
    }
    rows = await db["client_emails"].find(query, projection).sort("_id", 1).limit(limit).to_list(length=limit)
    return {"items": [
        {"record_id": str(row["_id"]), "document": jsonable_encoder(row, custom_encoder={ObjectId: str})}
        for row in rows
    ]}


@router.post("/markdown-archive/complete")
async def complete_markdown_archive(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Drop only content whose exact revision has already been archived to S3."""
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    record_id = str(payload.get("record_id") or "").strip()
    archived_revisions = payload.get("archived_revisions")
    pointer = payload.get("current_pointer")
    if not record_id or not isinstance(archived_revisions, list) or len(archived_revisions) > 100:
        raise HTTPException(422, "record_id and a bounded archived_revisions list are required")
    try:
        mongo_id: Any = ObjectId(record_id)
    except Exception:
        mongo_id = record_id
    doc = await db["client_emails"].find_one({"_id": mongo_id}, {
        "generated_reply.markdown": 1,
        "generated_reply.context_markdown": 1,
        "markdown_outbox": 1,
    })
    if not doc:
        return {"updated": False, "reason": "record_missing"}

    pending = doc.get("markdown_outbox") or {}
    current = {key: value for key, value in (doc.get("generated_reply") or {}).items()
               if key in {"markdown", "context_markdown"} and isinstance(value, str) and value}
    unset: Dict[str, str] = {}
    conditions: Dict[str, Any] = {"_id": mongo_id}
    for revision in archived_revisions:
        if not isinstance(revision, str) or revision != markdown_revision(pending.get(revision, {})):
            continue
        pair = pending.get(revision)
        if isinstance(pair, dict):
            path = f"markdown_outbox.{revision}"
            unset[path] = ""
            conditions[path] = pair

    updates: Dict[str, Any] = {}
    current_revision = markdown_revision(current) if current else ""
    if (current and isinstance(pointer, dict)
            and str(pointer.get("revision") or "") == current_revision
            and current_revision in archived_revisions):
        conditions["generated_reply.markdown"] = current["markdown"] if "markdown" in current else {"$exists": False}
        conditions["generated_reply.context_markdown"] = current["context_markdown"] if "context_markdown" in current else {"$exists": False}
        if "markdown" in current:
            unset["generated_reply.markdown"] = ""
        if "context_markdown" in current:
            unset["generated_reply.context_markdown"] = ""
        updates["generated_reply.markdown_s3"] = pointer
    if not unset and not updates:
        return {"updated": False, "reason": "nothing_to_finalize"}
    update_doc: Dict[str, Any] = {}
    if unset:
        update_doc["$unset"] = unset
    if updates:
        update_doc["$set"] = updates
    result = await db["client_emails"].update_one(conditions, update_doc)
    return {"updated": bool(result.modified_count)}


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


@router.get("/gmail-cooldown")
async def get_gmail_cooldown(
    now: str,
    cooldown_hours: int = Query(default=6, ge=1, le=48),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    current = _parse_datetime(now, "now")
    cooldown = await db["mail_send_cooldowns"].find_one(
        {"_id": "gmail_send_quota", "retry_after": {"$gt": current}},
        {"_id": 0, "retry_after": 1, "error_message": 1},
    )
    if cooldown:
        return {"active": True, "retry_after": cooldown.get("retry_after"), "source": "mail_send_cooldowns"}
    recent = await db["email_logs"].find_one(
        {
            "status": "failed",
            "error_message": {"$regex": "Gmail sending quota exceeded|Daily user sending limit exceeded|User-rate limit exceeded", "$options": "i"},
            "created_at": {"$gte": current - timedelta(hours=cooldown_hours)},
        },
        {"_id": 0, "created_at": 1},
        sort=[("created_at", -1)],
    )
    if recent and isinstance(recent.get("created_at"), datetime):
        return {
            "active": True,
            "retry_after": recent["created_at"] + timedelta(hours=cooldown_hours),
            "source": "recent_quota_failure",
        }
    return {"active": False}


@router.post("/gmail-cooldown")
async def record_gmail_cooldown(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    retry_after = _parse_datetime(payload.get("retry_after"), "retry_after")
    now = _parse_datetime(payload.get("now"), "now")
    await db["mail_send_cooldowns"].update_one(
        {"_id": "gmail_send_quota"},
        {"$set": {
            "retry_after": retry_after,
            "error_message": str(payload.get("error_message") or "")[:1000],
            "updated_at": now,
        }, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    return {"recorded": True, "retry_after": retry_after}


@router.post("/cleanup-logs")
async def cleanup_processed_email_logs(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    try:
        days_old = int(payload.get("days_old", 90))
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "days_old must be an integer") from exc
    if days_old < 1 or days_old > 3650:
        raise HTTPException(422, "days_old must be between 1 and 3650")
    cutoff = datetime.utcnow() - timedelta(days=days_old)
    result = await db["email_logs"].delete_many({
        "direction": "inbound",
        "processed": True,
        "created_at": {"$lte": cutoff},
    })
    return {"deleted": result.deleted_count}


@router.post("/purge-trainer-logs")
async def purge_trainer_email_logs(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Delete trainer communication history only when an authorized domain workflow requests it."""
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    trainer_ids = payload.get("trainer_ids") or []
    emails = payload.get("emails") or []
    if not isinstance(trainer_ids, list) or not isinstance(emails, list):
        raise HTTPException(422, "trainer_ids and emails must be lists")
    if len(trainer_ids) > 1000 or len(emails) > 1000:
        raise HTTPException(422, "At most 1000 trainer IDs and emails are allowed")
    trainer_ids = list(dict.fromkeys(str(value).strip() for value in trainer_ids if str(value).strip()))
    emails = list(dict.fromkeys(str(value).strip().lower() for value in emails if str(value).strip()))
    clauses = []
    if trainer_ids:
        clauses.append({"trainer_id": {"$in": trainer_ids}})
    if emails:
        clauses.extend([
            {"to_email": {"$in": emails}},
            {"trainer_email": {"$in": emails}},
        ])
    if not clauses:
        return {"deleted": 0}
    result = await db["email_logs"].delete_many({"$or": clauses})
    return {"deleted": result.deleted_count}


@router.post("/trainer-log-count")
async def trainer_email_log_count(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    trainer_ids = payload.get("trainer_ids") or []
    if not isinstance(trainer_ids, list) or len(trainer_ids) > 1000:
        raise HTTPException(422, "trainer_ids must be a list of at most 1000 IDs")
    ids = list(dict.fromkeys(str(value).strip() for value in trainer_ids if str(value).strip()))
    count = await db["email_logs"].count_documents({"trainer_id": {"$in": ids}}) if ids else 0
    return {"count": count}


@router.post("/test-log")
async def create_scheduler_test_log(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    try:
        hours_ago = int(payload.get("hours_ago", 4))
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "hours_ago must be an integer") from exc
    if hours_ago < 0 or hours_ago > 24 * 30:
        raise HTTPException(422, "hours_ago must be between 0 and 720")
    recipient = str(payload.get("to") or "").strip()
    if not recipient:
        raise HTTPException(422, "to is required")
    now = datetime.utcnow()
    sent_at = now - timedelta(hours=hours_ago)
    log = {
        "email_id": f"EMT-{uuid.uuid4().hex[:10].upper()}",
        "direction": "outbound",
        "recipient": recipient,
        "subject": "Test followup",
        "body_snippet": "Test body",
        "status": "sent",
        "customer_id": None,
        "requirement_id": str(payload.get("requirement_id") or "TEST-REQ"),
        "mail_type": str(payload.get("mail_type") or "mail1_reminder"),
        "trainer_name": str(payload.get("trainer_name") or "Test Trainer"),
        "sent_at": sent_at,
        "created_at": now,
        "updated_at": now,
        "reminder_sent": True,
    }
    await db["email_logs"].insert_one(log)
    return {"success": True, "email_id": log["email_id"], "sent_at": sent_at}


@router.get("/requirement-timeline/{requirement_id}")
async def requirement_email_timeline(
    requirement_id: str,
    limit: int = Query(default=200, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    requirement_id = requirement_id.strip()
    if not requirement_id:
        raise HTTPException(422, "requirement_id is required")
    items = await db["email_logs"].find(
        {"requirement_id": requirement_id}, {"_id": 0},
    ).sort("created_at", 1).limit(limit).to_list(length=limit)
    return {"items": items}


@router.get("/trainer-timeline/{trainer_email}")
async def internal_trainer_email_timeline(
    trainer_email: str,
    limit: int = Query(default=200, ge=1, le=300),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    trainer_email = trainer_email.strip().lower()
    if not trainer_email or len(trainer_email) > 320 or "@" not in trainer_email:
        raise HTTPException(422, "A valid trainer email is required")
    exact = {"$regex": "^" + re.escape(trainer_email) + "$", "$options": "i"}
    items = await db["email_logs"].find(
        {"$or": [
            {"from_email": exact}, {"sender": exact}, {"sender_email": exact},
            {"recipient": exact}, {"to_email": exact},
        ]},
        {"_id": 0},
    ).sort("created_at", -1).limit(limit).to_list(length=limit)
    return {"items": items}


@router.get("/trainer-id-timeline/{trainer_id}")
async def internal_trainer_id_email_timeline(
    trainer_id: str,
    limit: int = Query(default=200, ge=1, le=300),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    trainer_id = trainer_id.strip()
    if not trainer_id or len(trainer_id) > 160:
        raise HTTPException(422, "A valid trainer ID is required")
    items = await db["email_logs"].find(
        {"trainer_id": trainer_id}, {"_id": 0},
    ).sort("created_at", -1).limit(limit).to_list(length=limit)
    return {"items": items}


@router.get("/delivery-status/{idempotency_key}")
async def internal_delivery_status(
    idempotency_key: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    key = idempotency_key.strip()
    if not key or len(key) > 300:
        raise HTTPException(422, "A valid idempotency key is required")
    item = await db["email_logs"].find_one(
        {"idempotency_key": key},
        {"_id": 0, "email_id": 1, "status": 1, "sent_at": 1, "error_message": 1},
    )
    return {"item": item or {}}


@router.patch("/delivery-log/{email_id}")
async def update_internal_delivery_log(
    email_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    allowed = {
        "requirement_id", "trainer_id", "trainer_name", "trainer_email", "client_email", "client_name",
        "technology", "domain", "interview_scheduled", "interview_date", "date_time_text", "interview_link",
        "interview_at", "reminder_id", "whatsapp_reminder_status",
        "meet_link", "platform", "to_email", "trainer_email_sent", "client_email_sent",
        "client_interview_email_id", "trainer_interview_email_id", "source_trainer_email_id", "updated_at",
    }
    fields = payload.get("fields") if isinstance(payload, dict) else None
    if not isinstance(fields, dict) or not fields or set(fields) - allowed:
        raise HTTPException(422, "Only approved interview delivery fields may be updated")
    result = await db["email_logs"].update_one({"email_id": email_id}, {"$set": fields})
    if not result.matched_count:
        raise HTTPException(404, "Email delivery log not found")
    return {"updated": True}


@router.get("/interview-schedules")
async def internal_interview_schedules(
    reminder_id: str = Query(default="", max_length=200),
    limit: int = Query(default=200, ge=1, le=300),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    query: Dict[str, Any] = {"interview_scheduled": True}
    if reminder_id.strip():
        query["reminder_id"] = reminder_id.strip()
    rows = await db["email_logs"].find(query, {"_id": 0}).sort("interview_at", 1).limit(limit).to_list(length=limit)
    return {"items": rows}


@router.patch("/interview-schedules/{reminder_id}")
async def update_internal_interview_schedule(
    reminder_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    fields = payload.get("fields") if isinstance(payload, dict) else None
    allowed = {"whatsapp_reminder_status", "interview_at", "interview_link", "reminder_id", "updated_at"}
    if not isinstance(fields, dict) or not fields or set(fields) - allowed:
        raise HTTPException(422, "Only interview reminder fields may be updated")
    result = await db["email_logs"].update_one({"reminder_id": reminder_id}, {"$set": fields})
    return {"updated": bool(result.matched_count)}


@router.post("/requirement-timelines")
async def requirement_email_timelines(
    payload: Dict[str, Any],
    per_requirement_limit: int = Query(default=200, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    raw_ids = payload.get("requirement_ids")
    if not isinstance(raw_ids, list) or len(raw_ids) > 100:
        raise HTTPException(422, "requirement_ids must be a list of at most 100 IDs")
    requirement_ids = list(dict.fromkeys(
        str(value).strip() for value in raw_ids if value is not None and str(value).strip()
    ))
    if not requirement_ids:
        return {"timelines": {}}
    async def load_one(requirement_id: str) -> tuple[str, list]:
        items = await db["email_logs"].find(
            {"requirement_id": requirement_id}, {"_id": 0},
        ).sort("created_at", 1).limit(per_requirement_limit).to_list(length=per_requirement_limit)
        return requirement_id, items

    timelines = dict(await asyncio.gather(*(load_one(requirement_id) for requirement_id in requirement_ids)))
    return {"timelines": timelines}


@router.get("/client-messages/{requirement_id}")
async def internal_client_messages_for_trainer(
    requirement_id: str,
    trainer_id: str = Query(default="", max_length=120),
    trainer_email: str = Query(default="", max_length=320),
    limit: int = Query(default=10, ge=1, le=20),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return only requirement messages addressed to one trainer for evidence review."""
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    requirement_id = requirement_id.strip()
    trainer_id = trainer_id.strip()
    trainer_email = trainer_email.strip().lower()
    if not requirement_id or (not trainer_id and not trainer_email):
        raise HTTPException(422, "Requirement and trainer identity are required")
    identities = []
    if trainer_id:
        identities.append({"trainer_id": trainer_id})
    if trainer_email:
        identities.extend([
            {"from_email": {"$regex": "^" + re.escape(trainer_email) + "$", "$options": "i"}},
            {"sender": {"$regex": "^" + re.escape(trainer_email) + "$", "$options": "i"}},
        ])
    items = await db["client_emails"].find(
        {"requirement_id": requirement_id, "$or": identities},
        {"_id": 0, "requirement_id": 1, "trainer_id": 1, "from_email": 1, "sender": 1, "received_at": 1, "attachments": 1},
    ).sort("received_at", -1).limit(limit).to_list(length=limit)
    return {"items": items}


@router.get("/client-messages/by-email-id/{email_id}")
async def internal_client_message_by_id(
    email_id: str,
    include_attachments: bool = Query(default=False),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not _internal_authorized(x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    email_id = email_id.strip()
    if not email_id or len(email_id) > 200:
        raise HTTPException(422, "A valid email ID is required")
    projection = {
        "_id": 0, "email_id": 1, "from_name": 1, "from_email": 1, "subject": 1,
        "body": 1, "clean_body": 1, "raw_body": 1, "classification_body": 1,
        "received_at": 1, "created_at": 1,
    }
    if include_attachments:
        projection["attachments"] = 1
    message = await db["client_emails"].find_one({"email_id": email_id}, projection)
    return {"message": message or {}}
