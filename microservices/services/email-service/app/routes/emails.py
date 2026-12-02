"""Outbound email log management — list, retry, send-one, check-replies, schedule interview, send-client-slots."""
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Query
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

from shared.database.service import get_db
from app.gmail_client import generate_message_id, send_email_async

router = APIRouter()
logger = logging.getLogger(__name__)


class SendOneRequest(BaseModel):
    to: str
    subject: str
    body: str
    mail_type: Optional[str] = None
    trainer_id: Optional[str] = None
    requirement_id: Optional[str] = None
    smtp_config: Optional[Dict[str, Any]] = None


class ScheduleInterviewRequest(BaseModel):
    trainer_name: str
    trainer_email: str
    technology: str
    requirement_id: Optional[str] = None
    interview_date: Optional[str] = ""
    interview_link: Optional[str] = ""
    slot_start: Optional[str] = ""
    slot_end: Optional[str] = ""
    smtp_config: Optional[Dict[str, Any]] = None


class SendClientSlotsRequest(BaseModel):
    requirement_id: str
    trainer_slots: List[Dict[str, Any]] = []
    client_email: Optional[str] = ""
    client_name: Optional[str] = ""
    smtp_config: Optional[Dict[str, Any]] = None


class CheckRepliesRequest(BaseModel):
    since_days: int = 7
    max_messages: int = 50
    from_emails: Optional[List[str]] = None


# ─── GET /emails ──────────────────────────────────────────────────────────────

@router.get("")
async def list_emails(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    direction: Optional[str] = None,
    mail_type: Optional[str] = None,
    trainer_id: Optional[str] = None,
    requirement_id: Optional[str] = None,
    status: Optional[str] = None,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    query: Dict[str, Any] = {}
    if direction:
        query["direction"] = direction
    if mail_type:
        query["mail_type"] = mail_type
    if trainer_id:
        query["trainer_id"] = trainer_id
    if requirement_id:
        query["requirement_id"] = requirement_id
    if status:
        query["status"] = status

    total = await db["email_logs"].count_documents(query)
    skip = (page - 1) * page_size
    cursor = (
        db["email_logs"]
        .find(query, {"_id": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(page_size)
    )
    items = [d async for d in cursor]
    return {
        "success": True,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
        "emails": items,
    }


# ─── POST /emails/{email_id}/send-one ─────────────────────────────────────────

@router.post("/{email_id}/send-one")
async def send_one_email(
    email_id: str,
    payload: SendOneRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Send a single targeted email and log it."""
    from app.recipient_guard import recipient_error

    recipient_block = await recipient_error(
        db, payload.to, payload.requirement_id, payload.trainer_id, payload.mail_type,
    )
    if recipient_block:
        raise HTTPException(422, recipient_block)
    message_id_header = generate_message_id()
    success, error = await send_email_async(
        to=payload.to,
        subject=payload.subject,
        body=payload.body,
        smtp_config=payload.smtp_config,
        message_id_header=message_id_header,
    )
    now = datetime.utcnow()
    log = {
        "email_id": email_id,
        "direction": "outbound",
        "recipient": payload.to,
        "subject": payload.subject,
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "body_snippet": payload.body[:300],
        "status": "sent" if success else "failed",
        "mail_type": payload.mail_type,
        "trainer_id": payload.trainer_id,
        "requirement_id": payload.requirement_id,
        "sent_at": now if success else None,
        "error_message": error or "",
        "created_at": now,
        "updated_at": now,
    }
    await db["email_logs"].update_one(
        {"email_id": email_id},
        {"$set": log},
        upsert=True,
    )
    if not success:
        raise HTTPException(502, detail={"message": "Email delivery failed", "error": error})
    return {"success": True, "email_id": email_id, "sent_at": now.isoformat()}


# ─── POST /emails/{email_id}/retry ────────────────────────────────────────────

@router.post("/{email_id}/retry")
async def retry_email(
    email_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Re-send a previously failed outbound email."""
    from pymongo import ReturnDocument

    doc = await db["email_logs"].find_one({"email_id": email_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Email log not found")
    if doc.get("status") == "sent":
        return {"success": True, "message": "Already sent", "email_id": email_id}
    if doc.get("status") != "failed":
        raise HTTPException(409, "Only failed emails can be retried")

    direction = str(doc.get("direction") or "").strip().lower()
    recipient = str(doc.get("recipient") or doc.get("to_email") or "").strip()
    subject = str(doc.get("subject") or "").strip()
    body = doc.get("body")
    if direction not in {"", "outbound"}:
        raise HTTPException(409, "Only outbound emails can be retried")
    if not recipient or not subject or not isinstance(body, str) or not body.strip():
        raise HTTPException(422, "The failed log has no complete recipient, subject, and body; create a reviewed email instead")

    from app.recipient_guard import recipient_error

    recipient_block = await recipient_error(
        db,
        recipient,
        doc.get("requirement_id"),
        doc.get("trainer_id"),
        doc.get("mail_type"),
    )
    if recipient_block:
        raise HTTPException(422, recipient_block)

    # Claim the failed record before sending so two UI retries cannot both send.
    # Reuse the logical Message-ID when available to help downstream deduplication.
    attempt_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    claimed = await db["email_logs"].find_one_and_update(
        {
            "email_id": email_id,
            "status": "failed",
            "$or": [
                {"direction": "outbound"},
                {"direction": {"$exists": False}},
                {"direction": None},
                {"direction": ""},
            ],
        },
        {"$set": {
            "status": "retrying",
            "retry_attempt_id": attempt_id,
            "retry_started_at": now,
            "updated_at": now,
        }, "$inc": {"retry_count": 1}},
        return_document=ReturnDocument.AFTER,
    )
    if not claimed:
        current = await db["email_logs"].find_one({"email_id": email_id}, {"_id": 0, "status": 1}) or {}
        if current.get("status") == "sent":
            return {"success": True, "message": "Already sent", "email_id": email_id}
        raise HTTPException(409, "Email is no longer failed or another retry is already in progress")

    message_id_header = str(doc.get("message_id_header") or doc.get("gmail_message_id") or generate_message_id())
    try:
        success, error = await send_email_async(
            to=recipient,
            subject=subject,
            body=body,
            message_id_header=message_id_header,
        )
    except Exception as exc:
        logger.exception("Failed email retry raised for %s", email_id)
        success, error = False, f"Retry raised {type(exc).__name__}"

    finished_at = datetime.now(timezone.utc)
    finalized = await db["email_logs"].update_one(
        {"email_id": email_id, "status": "retrying", "retry_attempt_id": attempt_id},
        {
            "$set": {
                "status": "sent" if success else "failed",
                "gmail_message_id": message_id_header,
                "message_id_header": message_id_header,
                "sent_at": finished_at if success else None,
                "error_message": error or "",
                "updated_at": finished_at,
            },
            "$unset": {"retry_attempt_id": "", "retry_started_at": ""},
        },
    )
    if getattr(finalized, "modified_count", 0) != 1:
        logger.error("Retry outcome could not be recorded for email %s", email_id)
        raise HTTPException(503, "Email retry outcome could not be recorded; inspect delivery before retrying again")
    if not success:
        raise HTTPException(502, detail={"message": "Retry failed", "error": error})
    if doc.get("mail_type") == "client_po_request" and doc.get("requirement_id"):
        await db["requirements"].update_one(
            {"requirement_id": doc["requirement_id"]},
            {"$set": {
                "client_po_requested": True,
                "client_po_requested_at": finished_at,
                "po_request_status": "requested",
                "po_requested_at": finished_at,
                "updated_at": finished_at,
            }},
        )
    return {"success": True, "email_id": email_id, "sent_at": finished_at.isoformat()}


# ─── POST /emails/check-replies ───────────────────────────────────────────────

@router.post("/check-replies")
async def check_email_replies(
    background_tasks: BackgroundTasks,
    payload: CheckRepliesRequest = Body(default_factory=CheckRepliesRequest),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Poll Gmail inbox for replies, then process trainer/client automation."""
    from app.routes.inbox import _poll_and_store, _process_pending_client_emails

    async def _poll_then_process() -> None:
        await _poll_and_store(
            db,
            since_days=payload.since_days,
            max_messages=payload.max_messages,
            from_emails=payload.from_emails,
        )
        await _process_pending_client_emails(db, limit=payload.max_messages)

    background_tasks.add_task(_poll_then_process)
    return {"success": True, "message": "Reply check and automation processing triggered in background."}


# ─── POST /emails/{email_id}/schedule-interview ───────────────────────────────

@router.post("/{email_id}/schedule-interview")
async def schedule_interview(
    email_id: str,
    payload: ScheduleInterviewRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Send interview scheduling email to a trainer and update email log."""
    subject = f"Interview Slot Booking – {payload.technology}"
    link = payload.interview_link or ""
    date_line = f"\nScheduled: {payload.interview_date}" if payload.interview_date else ""
    body = (
        f"Dear {payload.trainer_name},\n\n"
        f"We are pleased to schedule your interview for the {payload.technology} training requirement.\n"
        f"{date_line}\n\n"
        f"Interview Details:\n"
        f"- Technology: {payload.technology}\n"
        f"- Duration: 30 minutes\n"
        + (f"- Join: {link}\n" if link else "")
        + "\nPlease confirm your availability.\n\nRegards,\nClahan Technologies\nsujithaofficial585@gmail.com"
    )

    # This legacy direct-send route must still use the shortlist identity,
    # rather than trusting an address supplied by the browser.
    existing = await db["email_logs"].find_one({"email_id": email_id}, {"_id": 0}) or {}
    trainer_id = existing.get("trainer_id") or ""
    from app.recipient_guard import recipient_error

    recipient_block = await recipient_error(
        db, payload.trainer_email, payload.requirement_id, trainer_id, "mail4",
    )
    if recipient_block:
        raise HTTPException(422, recipient_block)

    message_id_header = generate_message_id()
    success, error = await send_email_async(
        to=payload.trainer_email,
        subject=subject,
        body=body,
        smtp_config=payload.smtp_config,
        message_id_header=message_id_header,
    )
    now = datetime.utcnow()
    update: Dict[str, Any] = {
        "interview_scheduled": True,
        "interview_mail_sent": success,
        "gmail_message_id": message_id_header,
        "message_id_header": message_id_header,
        "interview_date": payload.interview_date,
        "interview_link": link,
        "interview_slot_start": payload.slot_start,
        "interview_slot_end": payload.slot_end,
        "updated_at": now,
    }
    await db["email_logs"].update_one({"email_id": email_id}, {"$set": update})
    if not success:
        raise HTTPException(502, detail={"error": error})
    return {"success": True, "email_id": email_id, "interview_scheduled": True}


# ─── POST /emails/{email_id}/send-client-slots ────────────────────────────────

@router.post("/{email_id}/send-client-slots")
async def send_client_slots(
    email_id: str,
    payload: SendClientSlotsRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Email trainer availability slots to the client."""
    doc = await db["email_logs"].find_one({"email_id": email_id}, {"_id": 0})
    client_email = payload.client_email
    client_name = payload.client_name or "Client"
    if not client_email and payload.requirement_id:
        req = await db["requirements"].find_one({"requirement_id": payload.requirement_id}, {"_id": 0}) or {}
        client_email = req.get("client_email", "")
        client_name = req.get("client_name") or req.get("client_company") or client_name

    if not client_email:
        raise HTTPException(400, "client_email is required")

    from app.recipient_guard import recipient_error

    recipient_block = await recipient_error(db, client_email, payload.requirement_id, "", "client_slots")
    if recipient_block:
        raise HTTPException(422, recipient_block)

    slots_text = "\n".join(
        f"Slot {i+1}: {s.get('date_display', '')} {s.get('time_display', '')}"
        for i, s in enumerate(payload.trainer_slots)
    ) or "Trainer availability slots will be shared shortly."

    subject = f"Interview Slots - {payload.requirement_id or 'Training'}"
    body = (
        f"Dear {client_name},\n\n"
        "We have coordinated suitable interview/discussion slots for the shortlisted trainer.\n\n"
        "Available slots:\n"
        f"{slots_text}\n\n"
        "Kindly confirm the preferred slot, and we will proceed with the meeting coordination.\n\nRegards,\nClahan Technologies\nsujithaofficial585@gmail.com"
    )
    message_id_header = generate_message_id()
    success, error = await send_email_async(
        to=client_email,
        subject=subject,
        body=body,
        message_id_header=message_id_header,
    )
    now = datetime.utcnow()
    await db["email_logs"].update_one(
        {"email_id": email_id},
        {"$set": {
            "client_slots_sent": success,
            "client_slots_sent_at": now,
            "gmail_message_id": message_id_header,
            "message_id_header": message_id_header,
            "updated_at": now,
        }},
    )
    if not success:
        raise HTTPException(502, detail={"error": error})
    return {"success": True, "email_id": email_id, "client_email": client_email}
