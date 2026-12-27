"""Outbound email log management — list, retry, send-one, check-replies, schedule interview, send-client-slots."""
import logging
import hmac
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, BackgroundTasks, Body, Depends, Header, HTTPException, Query
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel
from pymongo import ReturnDocument

from shared.database.service import get_db
from app.gmail_client import generate_message_id, send_email_async
from app.config import get_settings

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()


@router.get("/internal/export")
async def internal_export_email_logs(
    limit: int = Query(default=500, ge=1, le=1000),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return bounded email-owned log rows for document exports."""
    _require_internal_token(x_internal_service_token)
    items = await db["email_logs"].find({}, {"_id": 0}).sort(
        "created_at", -1,
    ).limit(limit).to_list(length=limit)
    return {"items": items}


@router.get("/internal/diagnostics/pending-auto-send")
async def internal_pending_auto_send_count(
    threshold: float = Query(ge=0, le=1),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return a count of eligible pending client replies without exposing email records."""
    _require_internal_token(x_internal_service_token)
    count = await db["client_emails"].count_documents({
        "reply_sent": {"$ne": True},
        "auto_send_eligible": True,
        "$expr": {"$gte": [{"$ifNull": ["$auto_send_confidence", "$confidence"]}, threshold]},
        "$or": [
            {"status": {"$in": ["pending_approval", "pending_review"]}},
            {"reply_status": {"$in": ["pending_approval", "pending_review"]}},
        ],
    })
    return {"pending_auto_send_count": count}


@router.get("/internal/source-context/{email_id}")
async def internal_source_email_context(
    email_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    item = await db["client_emails"].find_one({"email_id": email_id}, {
        "_id": 0, "email_id": 1, "from_name": 1, "from_email": 1, "subject": 1,
        "body": 1, "clean_body": 1, "raw_body": 1, "classification_body": 1,
        "received_at": 1, "created_at": 1,
    })
    return {"email": item or {}}


@router.get("/internal/agent-candidates")
async def internal_agent_email_candidates(
    kind: str = Query(default="client_emails", pattern="^(client_emails|interviews)$"),
    limit: int = Query(default=25, ge=1, le=100),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Expose bounded email-owned evidence to the agent-control runtime."""
    _require_internal_token(x_internal_service_token)
    if kind == "interviews":
        items = await db["email_logs"].find(
            {"interview_scheduled": True}, {"_id": 0},
        ).sort("interview_at", -1).limit(limit).to_list(length=limit)
        return {"interviews": items}
    items = await db["client_emails"].find(
        {"deleted": {"$ne": True}}, {"_id": 0},
    ).sort("updated_at", -1).limit(limit).to_list(length=limit)
    return {"emails": items}


@router.patch("/internal/client-emails/{email_id}/agent-state")
async def internal_update_client_email_agent_state(
    email_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Persist only agent-owned annotations on an email-owned record."""
    _require_internal_token(x_internal_service_token)
    allowed = {"agent_requirement_assessment", "agent_outreach_plan", "updated_at"}
    if not payload or set(payload) - allowed:
        raise HTTPException(422, "Unsupported email agent-state fields")
    updates = dict(payload)
    updates["updated_at"] = datetime.utcnow()
    result = await db["client_emails"].update_one(
        {"email_id": email_id, "deleted": {"$ne": True}}, {"$set": updates},
    )
    if not result.matched_count:
        raise HTTPException(404, "Source email not found")
    return {"updated": True, "email_id": email_id}


@router.patch("/internal/logs/{email_id}/reply-analysis")
async def internal_update_reply_analysis(
    email_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Persist a bounded reply classification on an email-owned log."""
    _require_internal_token(x_internal_service_token)
    sentiment = str(payload.get("sentiment") or "").strip().lower()
    action = str(payload.get("action") or "").strip().lower()
    if sentiment not in {"positive", "negative", "mixed", "neutral"} or action not in {
        "mark_interested", "mark_declined", "requires_review",
    }:
        raise HTTPException(422, "Reply analysis must include a valid sentiment and action")
    now = datetime.utcnow()
    result = await db["email_logs"].update_one(
        {"email_id": email_id},
        {"$set": {
            "sentiment": sentiment,
            "action": action,
            "replied": True,
            "reply_analyzed_at": now,
            "updated_at": now,
        }},
    )
    if not result.matched_count:
        raise HTTPException(404, "Email log not found")
    return {"updated": True, "email_id": email_id}


def _meet_bot_log_filter(log: Dict[str, Any]) -> Dict[str, Any]:
    link = str(log.get("interview_link") or log.get("meet_link") or "").strip()
    interview_at = log.get("interview_at")
    if not link or not interview_at:
        return {"email_id": str(log.get("email_id") or "")}
    return {"interview_at": interview_at, "$or": [
        {"interview_link": link}, {"meet_link": link},
    ]}


@router.post("/internal/meet-bot/claim")
async def internal_claim_meet_bot_meeting(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Atomically lease one due meeting from email-owned invitation records."""
    _require_internal_token(x_internal_service_token)
    active_links = payload.get("active_links") or []
    join_minutes = int(payload.get("join_minutes_before", 0))
    duration_minutes = int(payload.get("default_duration_minutes", 60))
    if not isinstance(active_links, list) or len(active_links) > 20 or not 0 <= join_minutes <= 60 or not 15 <= duration_minutes <= 240:
        raise HTTPException(422, "Invalid Meet bot claim parameters")
    if any(not isinstance(link, str) or len(link) > 300 for link in active_links):
        raise HTTPException(422, "Invalid active meeting link")
    now = datetime.utcnow()
    due_before = now + timedelta(minutes=join_minutes)
    query = {
        "interview_scheduled": True,
        "status": {"$ne": "cancelled"},
        "$nor": [{"interview_link": {"$in": active_links}}, {"meet_link": {"$in": active_links}}],
        "interview_at": {"$lte": due_before},
        "$and": [
            {"$or": [
                {"interview_end_at": {"$gt": now}},
                {"interview_end_at": None, "interview_at": {"$gt": now - timedelta(minutes=duration_minutes)}},
            ]},
            {"$or": [
                {"meet_bot_status": {"$exists": False}},
                {"meet_bot_status": "pending"},
                {"meet_bot_status": "retry_pending", "meet_bot_next_retry_at": {"$lte": now}},
                {"meet_bot_status": "claimed", "meet_bot_claimed_at": {"$lte": now - timedelta(minutes=5)}},
                {"meet_bot_status": "joining", "meet_bot_updated_at": {"$lte": now - timedelta(minutes=5)}},
                {"meet_bot_status": "joined", "meet_bot_updated_at": {"$lte": now - timedelta(minutes=5)}},
            ]},
            {"$or": [
                {"interview_link": {"$exists": True, "$nin": ["", None]}},
                {"meet_link": {"$exists": True, "$nin": ["", None]}},
            ]},
        ],
    }
    projection = {
        "_id": 0, "email_id": 1, "interview_link": 1, "meet_link": 1,
        "interview_at": 1, "interview_end_at": 1, "trainer_name": 1,
        "trainer_email": 1, "client_name": 1, "client_email": 1,
        "meet_bot_status": 1, "meet_bot_attempts": 1, "meet_bot_welcome_sent": 1,
        "meet_bot_welcome_chat_sent": 1,
    }
    meeting = await db["email_logs"].find_one_and_update(
        query,
        {"$set": {"meet_bot_status": "claimed", "meet_bot_claimed_at": now}, "$inc": {"meet_bot_attempts": 1}},
        projection=projection,
        return_document=ReturnDocument.AFTER,
        sort=[("interview_at", 1)],
    )
    return {"meeting": meeting or {}}


@router.get("/internal/meet-bot/{email_id}")
async def internal_get_meet_bot_meeting(
    email_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    meeting = await db["email_logs"].find_one({"email_id": email_id}, {
        "_id": 0, "email_id": 1, "interview_scheduled": 1, "status": 1,
        "interview_link": 1, "meet_link": 1, "interview_at": 1, "interview_end_at": 1,
        "trainer_name": 1, "trainer_email": 1, "client_name": 1, "client_email": 1,
        "meet_bot_status": 1, "meet_bot_attempts": 1, "meet_bot_welcome_sent": 1,
        "meet_bot_welcome_chat_sent": 1,
    })
    return {"meeting": meeting or {}}


@router.patch("/internal/meet-bot/{email_id}")
async def internal_update_meet_bot_meeting(
    email_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Persist Meet bot lifecycle and attendance fields on matching invitations."""
    _require_internal_token(x_internal_service_token)
    set_values = payload.get("set") or {}
    unset_values = payload.get("unset") or []
    if not isinstance(set_values, dict) or not isinstance(unset_values, list):
        raise HTTPException(422, "Invalid Meet bot update")
    allowed_prefixes = ("meet_bot_", "meet_attendance_", "trainer_attendance_", "client_attendance_")
    allowed_names = {"trainer_joined", "client_joined", "trainer_joined_at", "client_joined_at"}
    if any(not isinstance(key, str) or (key not in allowed_names and not key.startswith(allowed_prefixes)) for key in set_values):
        raise HTTPException(422, "Meet bot update contains unsupported fields")
    if any(not isinstance(key, str) or (key not in allowed_names and not key.startswith(allowed_prefixes)) for key in unset_values):
        raise HTTPException(422, "Meet bot update contains unsupported fields")
    source = await db["email_logs"].find_one({"email_id": email_id}, {"_id": 0, "email_id": 1, "interview_at": 1, "interview_link": 1, "meet_link": 1})
    if not source:
        raise HTTPException(404, "Meeting invitation not found")
    update: Dict[str, Any] = {}
    if set_values:
        update["$set"] = set_values
    if unset_values:
        update["$unset"] = {key: "" for key in unset_values}
    if update:
        result = await db["email_logs"].update_many(_meet_bot_log_filter(source), update)
        if not result.matched_count:
            raise HTTPException(404, "Meeting invitation not found")
    return {"updated": True, "email_id": email_id}


@router.get("/internal/lab-cost/client-deliveries")
async def internal_lab_cost_client_deliveries(
    limit: int = Query(default=200, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    query = {
        "direction": "outbound",
        "status": "sent",
        "mail_type": {"$in": ["client_slots", "client_lab_cost_revised", "client_lab_cost_estimate", "client_toc_and_lab_cost"]},
        "lab_cost_workbooks.0": {"$exists": True},
    }
    items = await db["email_logs"].find(
        query, {"_id": 0, "lab_cost_workbooks.content_base64": 0},
    ).sort("sent_at", -1).limit(limit).to_list(length=limit)
    return {"items": items}


@router.get("/internal/lab-cost/client-deliveries/{email_id}")
async def internal_lab_cost_client_delivery(
    email_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return one sent lab-cost delivery to the lab-cost owner service."""
    _require_internal_token(x_internal_service_token)
    item = await db["email_logs"].find_one(
        {
            "email_id": email_id,
            "direction": "outbound",
            "status": "sent",
            "lab_cost_workbooks.0": {"$exists": True},
        },
        {"_id": 0, "lab_cost_workbooks": 1},
    )
    return {"item": item or {}}


@router.get("/internal/commercial-evidence/{requirement_id}")
async def internal_commercial_email_evidence(
    requirement_id: str,
    trainer_id: str = "",
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return bounded outbound commercial messages for requirement analysis."""
    _require_internal_token(x_internal_service_token)
    query = {
        "requirement_id": requirement_id,
        "direction": "outbound",
        "status": "sent",
        "mail_type": {"$in": [
            "trainer_commercials_to_client",
            "commercial_details_notification",
            "client_budget_acknowledgment",
            "client_budget_revision_request",
            "trainer_rate_discussion",
        ]},
    }
    if trainer_id:
        query["trainer_id"] = trainer_id
    items = await db["email_logs"].find(
        query,
        {"_id": 0, "body": 1, "body_snippet": 1, "subject": 1, "created_at": 1},
    ).sort("created_at", -1).limit(5).to_list(length=5)
    return {"items": items}


@router.post("/internal/requirements/{requirement_id}/retry-client-handoff")
async def internal_retry_client_handoff_emails(
    requirement_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Re-enable intake emails after a requirement's handoff inputs changed."""
    _require_internal_token(x_internal_service_token)
    result = await db["client_emails"].update_many(
        {
            "requirement_id": requirement_id,
            "source_outbound_mail_type": {"$in": [
                "mail1", "mail1_reminder", "mail3", "mail3_slot_booking", "mail3_slot_followup",
            ]},
            "$or": [
                {"slot_result.reason": "client_handoff_needs_input"},
                {"slot_status": "client_handoff_needs_input"},
            ],
        },
        {"$set": {
            "processed": False,
            "auto_send_retry_after": None,
            "updated_at": datetime.utcnow(),
        }},
    )
    return {"updated": result.modified_count}


@router.post("/internal/requirements/{requirement_id}/mark-source-deleted")
async def internal_mark_requirement_source_deleted(
    requirement_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Mark source messages deleted when their owning requirement is removed."""
    _require_internal_token(x_internal_service_token)
    source_email_id = str(payload.get("source_email_id") or "").strip()
    gmail_message_id = str(payload.get("gmail_message_id") or "").strip()
    query: list[dict] = [{"requirement_id": requirement_id}]
    if source_email_id:
        query.append({"email_id": source_email_id})
    if gmail_message_id:
        query.extend([
            {"gmail_message_id": gmail_message_id},
            {"latest_gmail_message_id": gmail_message_id},
            {"thread_message_ids": gmail_message_id},
        ])
    now = datetime.utcnow()
    result = await db["client_emails"].update_many(
        {"$or": query},
        {"$set": {
            "status": "deleted",
            "reply_status": "deleted",
            "deleted": True,
            "deleted_requirement_id": requirement_id,
            "deleted_at": now,
            "processed": True,
            "pending_trainer_automation": False,
            "client_authorized_trainer_search": False,
            "updated_at": now,
        }, "$unset": {"requirement_id": ""}},
    )
    return {"updated": result.modified_count}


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


def _require_internal_token(token: Optional[str]) -> None:
    expected = settings.INTERNAL_SERVICE_TOKEN
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(401, "Valid internal service token required")


def _visible_dashboard_client_query(extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    statuses = [
        "pending_approval", "pending_review", "needs_manual_review", "received", "processed",
        "reply_failed", "send_failed", "trainer_email_failed", "trainer_email_missing",
        "calendar_failed", "client_email_failed",
    ]
    attention = {"needs_attention": True, "attention_resolved": {"$ne": True}}
    clauses: List[Dict[str, Any]] = [
        {"deleted": {"$ne": True}},
        {"status": {"$nin": ["spam", "ignored", "deleted"]}},
        {"reply_status": {"$nin": ["spam", "ignored", "deleted"]}},
        {"$or": [
            {"status": {"$in": statuses}}, {"reply_status": {"$in": statuses}},
            {"extracted.is_training_request": True},
            {"requirement_id": {"$exists": True, "$nin": ["", None]}}, attention,
        ]},
        {"$or": [
            {"extracted.is_training_request": True}, {"extracted.direct_request_language": True},
            {"requirement_id": {"$exists": True, "$nin": ["", None]}}, attention,
            {"$and": [
                {"reply_status": {"$in": ["pending_approval", "pending_review", "needs_manual_review"]}},
                {"$or": [
                    {"draft_reply": {"$exists": True, "$nin": ["", None]}},
                    {"ai_reply": {"$exists": True, "$nin": ["", None]}},
                    {"generated_reply.body": {"$exists": True, "$nin": ["", None]}},
                ]},
            ]},
        ]},
        {"$nor": [
            {"from_email": {"$regex": r"noreply|no-reply|donotreply|do-not-reply|postmaster|mailer-daemon|mail delivery subsystem|newsletter|updates-noreply|fraud[-_.]?prevention|security[-_.]?alert|recommendationnc|onlinecourses|@linkedin\.com$|@naukri\.com$|@googlemail\.com$|@alison\.com$|@reliancedigital\.in$|@nptel\.iitm\.ac\.in$", "$options": "i"}},
            {"from_name": {"$regex": r"noreply|no-reply|donotreply|do-not-reply|postmaster|mailer-daemon|mail delivery subsystem|newsletter|updates-noreply|fraud[-_.]?prevention|security[-_.]?alert|recommendationnc|onlinecourses|@linkedin\.com$|@naukri\.com$|@googlemail\.com$|@alison\.com$|@reliancedigital\.in$|@nptel\.iitm\.ac\.in$", "$options": "i"}},
            {"office_mail_category": {"$in": ["bounce", "system", "system_notification", "newsletter", "marketing", "job_alert"]}},
            {"email_classification.scenario": {"$in": ["bounce", "system", "system_notification", "newsletter", "marketing", "job_alert", "fraud_security", "legal_notice"]}},
            {"email_classification.person_type": {"$in": ["bounce", "system"]}},
            {"email_classification.safety_reasons": {"$in": ["fraud_security", "legal_notice"]}},
            {"email_classification.matched_scenarios": {"$in": ["fraud_security", "legal_notice"]}},
            {"extracted.is_non_client_email": True},
        ]},
    ]
    if extra:
        clauses.append(extra)
    return {"$and": clauses}


@router.get("/internal/logs")
async def list_email_logs_internal(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    customer_id: Optional[str] = None,
    direction: Optional[str] = None,
    status: Optional[str] = None,
    x_internal_service_token: Optional[str] = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    query: Dict[str, Any] = {}
    if customer_id:
        query["customer_id"] = customer_id
    if direction:
        query["direction"] = direction
    if status:
        query["status"] = status
    collection = db["email_logs"]
    total = await collection.count_documents(query)
    projection = {
        "_id": 1,
        "customer_id": 1,
        "requirement_id": 1,
        "gmail_message_id": 1,
        "gmail_thread_id": 1,
        "subject": 1,
        "sender": 1,
        "recipient": 1,
        "body_snippet": 1,
        "direction": 1,
        "status": 1,
        "processed": 1,
        "ai_analysis": 1,
        "metadata": 1,
        "created_at": 1,
        "updated_at": 1,
    }
    cursor = collection.find(query, projection).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size)
    items = []
    async for item in cursor:
        item["_id"] = str(item["_id"])
        items.append(item)
    return {"items": items, "total": total, "page": page, "page_size": page_size}


@router.get("/internal/dashboard-summary")
async def email_dashboard_summary_internal(
    since: datetime,
    today_start: datetime,
    x_internal_service_token: Optional[str] = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Email-owned dashboard counters; callers never query email collections."""
    _require_internal_token(x_internal_service_token)
    logs = db["email_logs"]
    client_emails = db["client_emails"]
    outbound = {"direction": {"$ne": "inbound"}}
    sent = {**outbound, "status": "sent"}
    inbound_reply = {
        "direction": "inbound",
        "source_outbound_email_id": {"$exists": True, "$nin": ["", None]},
    }
    inbound_ids = await logs.distinct("source_outbound_email_id", inbound_reply)
    replied_ids = await logs.distinct("email_id", {**outbound, "reply_received": True})
    reply_ids = {str(value).strip() for value in [*inbound_ids, *replied_ids] if value}
    recent_inbound_ids = await logs.distinct("source_outbound_email_id", {
        **inbound_reply, "received_at": {"$gte": since},
    })
    recent_replied_ids = await logs.distinct("email_id", {
        **outbound, "reply_received": True, "reply_received_at": {"$gte": since},
    })
    return {
        "sent_total": await logs.count_documents(sent),
        "sent_since": await logs.count_documents({**sent, "sent_at": {"$gte": since}}),
        "failed": await logs.count_documents({**outbound, "status": "failed"}),
        "replies_total": len(reply_ids),
        "replies_since": len({str(value).strip() for value in [*recent_inbound_ids, *recent_replied_ids] if value}),
        "inbox_pending": await client_emails.count_documents(_visible_dashboard_client_query({"processed": {"$ne": True}})),
        "client_requests_total": await client_emails.count_documents(_visible_dashboard_client_query()),
        "client_requests_today": await client_emails.count_documents(_visible_dashboard_client_query({"created_at": {"$gte": today_start}})),
        "client_pending": await client_emails.count_documents(_visible_dashboard_client_query({"$or": [
            {"reply_status": {"$in": ["pending_approval", "pending_review", "needs_manual_review"]}},
            {"status": {"$in": ["pending_approval", "pending_review", "needs_manual_review"]}},
            {"needs_attention": True, "attention_resolved": {"$ne": True}},
        ]})),
        "client_needs_attention": await client_emails.count_documents(_visible_dashboard_client_query({"needs_attention": True, "attention_resolved": {"$ne": True}})),
        "client_requirements_created": await client_emails.count_documents(_visible_dashboard_client_query({"requirement_id": {"$exists": True, "$nin": ["", None]}})),
    }


@router.get("/internal/dashboard-analytics")
async def email_dashboard_analytics_internal(
    start_at: datetime,
    end_at: datetime,
    x_internal_service_token: Optional[str] = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Email-owned chart buckets for dashboard analytics."""
    _require_internal_token(x_internal_service_token)
    logs = db["email_logs"]

    def event_range(field: str, start: datetime, end: datetime) -> Dict[str, Any]:
        return {"$or": [
            {field: {"$gte": start, "$lte": end}},
            {field: {"$exists": False}, "created_at": {"$gte": start, "$lte": end}},
            {field: None, "created_at": {"$gte": start, "$lte": end}},
        ]}

    email_pipeline = [
        {"$match": {"$and": [
            {"direction": {"$ne": "inbound"}}, {"status": "sent"}, event_range("sent_at", start_at, end_at),
        ]}},
        {"$addFields": {"bucket_date": {"$ifNull": ["$sent_at", "$created_at"]}}},
        {"$group": {"_id": {"year": {"$year": "$bucket_date"}, "month": {"$month": "$bucket_date"}, "day": {"$dayOfMonth": "$bucket_date"}}, "count": {"$sum": 1}}},
        {"$sort": {"_id.year": 1, "_id.month": 1, "_id.day": 1}},
    ]
    email_series = [row async for row in logs.aggregate(email_pipeline)]
    inbound = {
        "direction": "inbound",
        "source_outbound_email_id": {"$exists": True, "$nin": ["", None]},
        **event_range("received_at", start_at, end_at),
    }
    outbound = {
        "direction": {"$ne": "inbound"}, "reply_received": True,
        **event_range("reply_received_at", start_at, end_at),
    }
    reply_pipeline = [
        {"$match": {"$or": [inbound, outbound]}},
        {"$addFields": {
            "reply_thread_id": {"$cond": [{"$eq": ["$direction", "inbound"]}, "$source_outbound_email_id", "$email_id"]},
            "bucket_date": {"$cond": [
                {"$eq": ["$direction", "inbound"]}, {"$ifNull": ["$received_at", "$created_at"]},
                {"$ifNull": ["$reply_received_at", "$created_at"]},
            ]},
        }},
        {"$group": {"_id": "$reply_thread_id", "bucket_date": {"$min": "$bucket_date"}}},
        {"$group": {"_id": {"year": {"$year": "$bucket_date"}, "month": {"$month": "$bucket_date"}, "day": {"$dayOfMonth": "$bucket_date"}}, "count": {"$sum": 1}}},
        {"$sort": {"_id.year": 1, "_id.month": 1, "_id.day": 1}},
    ]
    reply_series = [row async for row in logs.aggregate(reply_pipeline)]

    def as_series(rows: list, field: str) -> list:
        return [{
            "date": f"{row['_id']['year']}-{row['_id']['month']:02d}-{row['_id']['day']:02d}",
            field: int(row.get("count") or 0),
        } for row in rows]

    trend = []
    for offset in range(3, -1, -1):
        week_end = end_at - timedelta(days=offset * 7)
        week_start = week_end - timedelta(days=6)
        sent = await logs.count_documents({"$and": [
            {"direction": {"$ne": "inbound"}}, {"status": "sent"}, event_range("sent_at", week_start, week_end),
        ]})
        week_inbound = await logs.distinct("source_outbound_email_id", {
            "direction": "inbound", "source_outbound_email_id": {"$exists": True, "$nin": ["", None]},
            **event_range("received_at", week_start, week_end),
        })
        week_outbound = await logs.distinct("email_id", {
            "direction": {"$ne": "inbound"}, "reply_received": True,
            **event_range("reply_received_at", week_start, week_end),
        })
        replies = len({str(value).strip() for value in [*week_inbound, *week_outbound] if value})
        trend.append({"week": week_start.strftime("%d %b"), "sent": sent,
                      "reply_rate": round(replies * 100 / sent, 1) if sent else 0.0})
    return {"emails_over_time": as_series(email_series, "emails_sent"),
            "email_replies_over_time": as_series(reply_series, "replies"),
            "reply_rate_trend": trend}


@router.get("/internal/logs/{log_id}")
async def get_email_log_internal(
    log_id: str,
    x_internal_service_token: Optional[str] = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    try:
        object_id = ObjectId(log_id)
    except Exception as exc:
        raise HTTPException(404, "Email log not found") from exc
    item = await db["email_logs"].find_one({"_id": object_id}, projection={
        "_id": 1,
        "customer_id": 1,
        "requirement_id": 1,
        "gmail_message_id": 1,
        "gmail_thread_id": 1,
        "subject": 1,
        "sender": 1,
        "recipient": 1,
        "body_snippet": 1,
        "direction": 1,
        "status": 1,
        "processed": 1,
        "ai_analysis": 1,
        "metadata": 1,
        "created_at": 1,
        "updated_at": 1,
    })
    if not item:
        raise HTTPException(404, "Email log not found")
    item["_id"] = str(item["_id"])
    return item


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
        from app.clients.workflow_context import update_requirement_finance_status

        await update_requirement_finance_status(
            doc["requirement_id"], {
                "client_po_requested": True,
                "client_po_requested_at": finished_at,
                "po_request_status": "requested",
                "po_requested_at": finished_at,
            },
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
        from app.clients.workflow_context import get_requirement

        req = await get_requirement(payload.requirement_id)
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
