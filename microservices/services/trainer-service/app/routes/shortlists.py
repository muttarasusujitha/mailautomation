"""Shortlist management — send mail, send interview link, send client slots."""
import asyncio
import base64
import hmac
from html import escape
import logging
import math
import re
import uuid
from datetime import datetime, timedelta, timezone
from email.utils import parseaddr
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel
from pymongo import UpdateOne

from shared.database.service import get_db
from shared.trainer_availability import (
    TERMINAL_REQUIREMENT_STATES,
    trainer_has_date_conflict as shared_trainer_has_date_conflict,
    sync_trainer_date_reservations,
    training_date_keys,
)
from app.clients.resume_evidence import download_resume_file, request_resume_evidence
from app.clients.auth import get_admin_settings_section
from app.clients.email import (
    get_client_messages_for_trainer, get_delivery_status, get_requirement_email_timeline,
    get_trainer_email_timeline, update_delivery_log,
)
from app.clients.travel import create_booking_task, get_booking_task, update_booking_task
from shared.trainer_identity import linkedin_profile_url
from shared.trainer_documents import document_request_text, requested_documents, matching_document, requires_issuer_check
from app.config import get_settings
from app.clients.workflow_context import (
    get_generation_mode, get_requirement, get_requirements_by_ids, get_selected_requirement_rows,
    update_requirement_finance_status,
)
from app.toc_pdf_template import build_toc_html

router = APIRouter()
logger = logging.getLogger(__name__)
settings = get_settings()
LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))


def _require_internal_token(token: str | None) -> None:
    expected = settings.INTERNAL_SERVICE_TOKEN
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(401, "Valid internal service token required")


_LOGISTICS_QUERY_FIELDS = {
    "query_id", "query_type", "requirement_id", "trainer_id", "trainer_name", "trainer_email", "client_email",
    "clarification_subject", "clarification_message_id", "trainer_question", "status", "generation_source",
    "created_at", "updated_at", "client_answer_received_at", "trainer_answer_received_at",
    "required_fields", "logistics_snapshot", "partial_client_answer",
    "partial_client_venue", "partial_client_maps_url", "partial_client_travel_terms", "partial_accommodation",
    "partial_food", "logistics_answers", "logistics_owners", "pending_booking_documents", "missing_confirmations",
    "client_answer", "forwarded_attachment_names", "trainer_whatsapp_status", "trainer_whatsapp_id",
    "trainer_whatsapp_error", "trainer_answer",
}


def _restore_logistics_timestamps(document: dict) -> dict:
    restored = dict(document)
    for field in ("created_at", "updated_at", "client_answer_received_at", "trainer_answer_received_at"):
        value = restored.get(field)
        if isinstance(value, str):
            try:
                restored[field] = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                pass
    return restored


@router.post("/internal/logistics-queries")
async def internal_create_logistics_query(
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    if not isinstance(payload, dict) or set(payload) - _LOGISTICS_QUERY_FIELDS:
        raise HTTPException(422, "Invalid logistics query fields")
    if not payload.get("query_id") or not payload.get("requirement_id"):
        raise HTTPException(422, "query_id and requirement_id are required")
    await db["trainer_logistics_queries"].insert_one(_restore_logistics_timestamps(payload))
    return {"created": True, "query_id": payload["query_id"]}


@router.get("/internal/logistics-queries/open-client")
async def internal_open_client_logistics_query(
    client_email: str,
    requirement_id: str = "",
    trainer_id: str = "",
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    if not client_email.strip() or len(client_email) > 320:
        raise HTTPException(422, "A valid client email is required")
    query: dict = {
        "client_email": {"$regex": f"^{re.escape(client_email.strip())}$", "$options": "i"},
        "status": "client_asked",
    }
    if requirement_id.strip():
        query["requirement_id"] = requirement_id.strip()
    if trainer_id.strip():
        query["trainer_id"] = trainer_id.strip()
    row = await db["trainer_logistics_queries"].find_one(
        query, {"_id": 0}, sort=[("created_at", -1)],
    )
    return {"query": row or {}}


@router.patch("/internal/logistics-queries/by-id/{query_id}")
async def internal_patch_logistics_query(
    query_id: str,
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    fields = payload.get("fields") if isinstance(payload, dict) else None
    if not isinstance(fields, dict) or not fields or set(fields) - _LOGISTICS_QUERY_FIELDS:
        raise HTTPException(422, "Invalid logistics query update fields")
    fields = _restore_logistics_timestamps(fields)
    result = await db["trainer_logistics_queries"].update_one(
        {"query_id": query_id}, {"$set": fields},
    )
    return {"matched": bool(result.matched_count), "modified": bool(result.modified_count)}


@router.patch("/internal/logistics-queries/match")
async def internal_patch_matching_logistics_query(
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    filters = payload.get("filters") if isinstance(payload, dict) else None
    fields = payload.get("fields") if isinstance(payload, dict) else None
    allowed_filters = {"requirement_id", "trainer_id", "query_type", "status"}
    if not isinstance(filters, dict) or not filters or set(filters) - allowed_filters:
        raise HTTPException(422, "Invalid logistics query match fields")
    if not isinstance(fields, dict) or not fields or set(fields) - _LOGISTICS_QUERY_FIELDS:
        raise HTTPException(422, "Invalid logistics query update fields")
    fields = _restore_logistics_timestamps(fields)
    result = await db["trainer_logistics_queries"].update_one(filters, {"$set": fields})
    return {"matched": bool(result.matched_count), "modified": bool(result.modified_count)}


@router.put("/internal/logistics-queries/initial")
async def internal_upsert_initial_logistics_query(
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    fields = payload.get("fields") if isinstance(payload, dict) else None
    query_id = str(fields.get("query_id") or "") if isinstance(fields, dict) else ""
    if not query_id or set(fields) - _LOGISTICS_QUERY_FIELDS:
        raise HTTPException(422, "Invalid initial logistics query fields")
    fields = _restore_logistics_timestamps(fields)
    created_at = fields.pop("created_at", None)
    update = {"$set": fields}
    if created_at is not None:
        update["$setOnInsert"] = {"created_at": created_at}
    await db["trainer_logistics_queries"].update_one({"_id": query_id}, update, upsert=True)
    return {"recorded": True, "query_id": query_id}


@router.get("/internal/by-requirement/{requirement_id}")
async def internal_shortlist_by_requirement(
    requirement_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    document = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0})
    return {"shortlist": document or {}}


@router.get("/internal/active-slot-context")
async def internal_active_slot_context_by_email(
    trainer_email: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Find the most recent active shortlist handoff for a trainer email."""
    _require_internal_token(x_internal_service_token)
    email = trainer_email.strip()
    if not email or len(email) > 320:
        raise HTTPException(422, "A valid trainer email is required")
    email_match = {"$regex": f"^{re.escape(email)}$", "$options": "i"}
    document = await db["shortlists"].find_one(
        {"top_trainers": {"$elemMatch": {
            "$or": [{"email": email_match}, {"trainer_email": email_match}],
            "pipeline_status": {"$in": ["slot_booked", "details_received", "waiting_reply3"]},
        }}},
        {"_id": 0}, sort=[("updated_at", -1), ("created_at", -1)],
    )
    if not document:
        return {"requirement_id": "", "trainer_id": "", "shortlist": {}, "trainer": {}}
    trainer = next((
        item for item in document.get("top_trainers") or []
        if _email_address(item.get("email") or item.get("trainer_email")) == email.lower()
        and _clean(item.get("pipeline_status") or item.get("slot_status")).lower()
        in {"slot_booked", "details_received", "waiting_reply3", "sent_to_client", "clarification_sent"}
    ), {})
    if not trainer:
        return {"requirement_id": "", "trainer_id": "", "shortlist": {}, "trainer": {}}
    return {
        "requirement_id": _clean(document.get("requirement_id")),
        "trainer_id": _clean(trainer.get("trainer_id")),
        "shortlist": document,
        "trainer": trainer,
    }


@router.get("/internal/export")
async def internal_export_shortlists(
    limit: int = Query(default=500, ge=1, le=1000),
    requirement_id: str = Query(default="", max_length=120),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Provide bounded shortlist records for document-service exports."""
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    query = {"requirement_id": requirement_id} if requirement_id.strip() else {}
    documents = await db["shortlists"].find(query, {"_id": 0}).sort(
        "updated_at", -1,
    ).limit(limit).to_list(length=limit)
    return {"items": documents}


@router.patch("/internal/by-requirement/{requirement_id}/selection")
async def internal_select_trainer(
    requirement_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Record the client's shortlist decision and return the selected contact."""
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    trainer_id = str(payload.get("trainer_id") or "").strip()
    if not trainer_id:
        raise HTTPException(422, "trainer_id is required")
    trainer_name = str(payload.get("trainer_name") or "").strip()
    now = datetime.utcnow()
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id},
        {"$set": {
            "selected_trainer_id": trainer_id,
            "selected_trainer_name": trainer_name,
            "selection_status": "selected",
            "top_trainers.$[selected].selected": True,
            "top_trainers.$[selected].selection_status": "selected",
            "top_trainers.$[selected].pipeline_status": "selected",
            "updated_at": now,
        }},
        array_filters=[{"selected.trainer_id": trainer_id}],
    )
    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    trainer = next(
        (item for item in (shortlist.get("top_trainers") or []) if str(item.get("trainer_id") or "") == trainer_id),
        None,
    )
    if not trainer:
        trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0}) or {}
    return {"shortlist": shortlist, "trainer": trainer}


@router.patch("/internal/by-requirement/{requirement_id}/trainer/{trainer_id}/state")
async def internal_update_shortlist_trainer_state(
    requirement_id: str,
    trainer_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Apply an allowlisted trainer-pipeline state change in its owner service."""
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    allowed = {
        "pipeline_status", "last_mail_type", "last_mail_type_attempted", "last_mail_attempted_at",
        "last_mailed_at", "last_mail_error", "reply_status", "last_reply_at", "last_reply_email_id",
        "last_reply_snippet", "reply_sentiment", "mail1_replied_at", "mail2_replied_at",
        "trainer_details_received", "trainer_details_received_at", "missing_requested_details", "updated_at",
        "next_candidate_after_rejection", "activated_after_rejection_at",
        "client_po_received", "client_po_received_at", "client_po_status",
        "commercial_status", "commercial_rejected_at", "commercial_reply_review_at", "commercial_accepted_at",
        "slot_status", "reschedule_trainer_reply", "slot_rejected_at", "reschedule_requested",
        "reschedule_requested_by", "reschedule_client_date_email_id", "slot_reply_at", "slot_reply_text",
        "client_slot_error", "client_slots_sent", "client_slots_sent_at", "client_slots_email_id",
        "client_handoff_error_detail", "client_handoff_retry_after", "client_handoff_input_version",
        "interview_scheduled", "interview_date", "interview_at", "interview_link", "meet_link",
        "selected", "selected_at", "rejected_at", "client_commercial_approved_at",
        "client_budget_amount", "trainer_target_rate", "commercial_negotiation_sent_at",
        "client_commercial_sent", "client_commercial_sent_at",
        "client_commercial_forward_status", "client_commercial_forward_error",
        "reschedule_slots_sent_at", "client_handoff_attempts", "document_review", "requirement_fit",
        "requirement_fit_score", "requirement_fit_status", "linkedin_url", "linkedin_profile_url",
        "client_toc_received_email_id", "toc_status", "toc_received_at", "toc_reply_email_id", "toc_reply_text",
        "client_commercial_sent_at", "rejected_at", "reschedule_request_text", "reschedule_requested_date",
        "reschedule_forward_email_id", "reschedule_client_date_email_id",
        "post_interview_logistics.client_partial_answer", "post_interview_logistics.missing_client_confirmations",
        "post_interview_logistics.client_confirmed_venue", "post_interview_logistics.client_confirmed_maps_url",
        "post_interview_logistics.client_confirmed_travel_terms", "post_interview_logistics.map_pin_confirmed",
        "post_interview_logistics.status", "post_interview_logistics.travel_budget_confirmed",
        "post_interview_logistics.final_package_ready", "post_interview_logistics.trainer_whatsapp_status",
        "post_interview_logistics.trainer_whatsapp_id", "post_interview_logistics.trainer_whatsapp_error",
        "post_interview_logistics.forwarded_booking_documents", "post_interview_logistics.trainer_reply",
        "post_interview_logistics.trainer_reply_received_at",
        "toc_email_id", "client_toc_email_id", "toc_requested_at", "client_schedule_sending",
        "client_email_sent", "trainer_email_sent", "calendar_event", "calendar_event_id",
        "google_meet_error", "reschedule_phone_notifications", "reschedule_phone_notified_at",
        "declined_at", "decline_reason", "pending_slot_reply_text", "availability_text", "slot_count",
    }
    updates = payload.get("set")
    shortlist_updates = payload.get("shortlist_set") or {}
    conditions = payload.get("only_if") or {}
    not_equal = payload.get("not_equal") or {}
    increments = payload.get("inc") or {}
    if (not isinstance(updates, dict) or not updates or set(updates) - allowed
            or not isinstance(shortlist_updates, dict)
            or set(shortlist_updates) - {"pipeline_summary.status", "pipeline_summary.current_stage", "selection_status"}
            or not isinstance(conditions, dict) or set(conditions) - allowed
            or not isinstance(not_equal, dict) or set(not_equal) - allowed
            or not isinstance(increments, dict) or set(increments) - {"client_handoff_attempts"}
            or len(str(payload)) > 12_000):
        raise HTTPException(422, "Shortlist state update contains unsupported fields")
    if any(isinstance(value, (dict, list)) for value in [*conditions.values(), *not_equal.values()]):
        raise HTTPException(422, "Shortlist state conditions must be scalar values")
    trainer_query: Dict[str, Any] = {
        "trainer_id": trainer_id, **conditions,
        **{key: {"$ne": value} for key, value in not_equal.items()},
    }
    set_fields = {f"top_trainers.$.{key}": value for key, value in updates.items()}
    set_fields.update(shortlist_updates)
    set_fields["updated_at"] = datetime.utcnow()
    update_doc: Dict[str, Any] = {"$set": set_fields}
    if increments:
        if any(not isinstance(value, int) or value < 0 for value in increments.values()):
            raise HTTPException(422, "Shortlist state increments must be non-negative integers")
        update_doc["$inc"] = {f"top_trainers.$.{key}": value for key, value in increments.items()}
    result = await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers": {"$elemMatch": trainer_query}},
        update_doc,
    )
    return {"matched": bool(result.matched_count), "updated": bool(result.modified_count)}


@router.post("/internal/by-requirement/{requirement_id}/trainer/{trainer_id}/client-schedule-claim")
async def internal_claim_client_schedule_delivery(
    requirement_id: str,
    trainer_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Atomically claim one client interview-schedule delivery in trainer-service."""
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    meeting_link = str(payload.get("meeting_link") or "").strip()
    if len(meeting_link) > 2048 or set(payload) - {"meeting_link", "claimed_at"}:
        raise HTTPException(422, "Invalid client schedule claim")
    claimed_at = payload.get("claimed_at") or datetime.utcnow()
    result = await db["shortlists"].update_one(
        {
            "requirement_id": requirement_id,
            "top_trainers": {
                "$elemMatch": {
                    "trainer_id": trainer_id,
                    "client_schedule_sending": {"$ne": True},
                    "$or": [
                        {"client_email_sent": {"$ne": True}},
                        {"meet_link": {"$ne": meeting_link}},
                        {"interview_link": {"$ne": meeting_link}},
                    ],
                },
            },
        },
        {"$set": {
            "top_trainers.$.client_schedule_sending": True,
            "top_trainers.$.updated_at": claimed_at,
            "updated_at": claimed_at,
        }},
    )
    return {"claimed": bool(result.modified_count)}


@router.delete("/internal/by-requirement/{requirement_id}", status_code=204)
async def internal_delete_requirement_trainer_state(
    requirement_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Remove trainer-owned shortlist and reservations for a deleted requirement."""
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    await db["shortlists"].delete_many({"requirement_id": requirement_id})
    await db["trainer_date_reservations"].delete_many({"requirement_id": requirement_id})


@router.post("/internal/availability-reservations")
async def internal_sync_availability_reservations(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Atomically reserve or release availability in the trainer owner service."""
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    trainer_id = str(payload.get("trainer_id") or "").strip()
    requirement = payload.get("requirement")
    requirement_id = str(payload.get("requirement_id") or "").strip()
    if not requirement_id or not isinstance(requirement, dict):
        raise HTTPException(422, "requirement_id and requirement are required")
    linked_shortlists = await db["shortlists"].find(
        {"requirement_id": {"$ne": requirement_id}, "top_trainers.trainer_id": trainer_id},
        {"_id": 0, "requirement_id": 1},
    ).limit(5000).to_list(length=5000) if trainer_id else []
    linked_ids = list(dict.fromkeys(
        str(row.get("requirement_id") or "").strip()
        for row in linked_shortlists if str(row.get("requirement_id") or "").strip()
    ))
    linked_requirements = await get_requirements_by_ids(linked_ids)
    selected_requirements = await get_selected_requirement_rows(requirement_id, trainer_id) if trainer_id else []
    acquired, status, reserved_dates = await sync_trainer_date_reservations(
        db,
        requirement_id,
        trainer_id,
        requirement,
        linked_requirements=linked_requirements,
        selected_requirements=selected_requirements,
    )
    return {"acquired": acquired, "status": status, "reserved_dates": reserved_dates}


@router.post("/internal/by-requirements")
async def internal_shortlists_by_requirements(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    raw_ids = payload.get("requirement_ids")
    if not isinstance(raw_ids, list) or len(raw_ids) > 200:
        raise HTTPException(422, "requirement_ids must be a list of at most 200 IDs")
    requirement_ids = list(dict.fromkeys(
        str(value).strip() for value in raw_ids if value is not None and str(value).strip()
    ))
    if not requirement_ids:
        return {"shortlists": {}}
    documents = await db["shortlists"].find(
        {"requirement_id": {"$in": requirement_ids}}, {"_id": 0},
    ).limit(200).to_list(length=200)
    return {"shortlists": {str(document.get("requirement_id")): document for document in documents}}


@router.put("/internal/matching-result/{requirement_id}")
async def internal_save_matching_result(
    requirement_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Persist a match result in the service that owns shortlist state."""
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    document = payload.get("shortlist")
    if not isinstance(document, dict) or str(document.get("requirement_id") or "") != requirement_id:
        raise HTTPException(422, "A matching result for this requirement is required")
    trainers = document.get("top_trainers")
    if not isinstance(trainers, list) or len(trainers) > 20:
        raise HTTPException(422, "top_trainers must be a list of at most 20 trainers")

    existing = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    old_by_id = {
        _clean(item.get("trainer_id")): item
        for item in (existing.get("top_trainers") or [])
        if _clean(item.get("trainer_id"))
    }
    merged = []
    for rank, candidate in enumerate(trainers, start=1):
        if not isinstance(candidate, dict) or not _clean(candidate.get("trainer_id")):
            continue
        item = dict(candidate)
        item["rank"] = rank
        old = old_by_id.get(_clean(item.get("trainer_id")))
        if old:
            item.update(_merge_pipeline_state(item, old))
        item.setdefault("pipeline_status", "shortlisted")
        merged.append(item)

    now = datetime.utcnow()
    saved = {key: value for key, value in document.items() if key not in {"_id", "shortlist_id", "created_at"}}
    saved.update({"requirement_id": requirement_id, "top_trainers": merged, "updated_at": now})
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id},
        {"$set": saved, "$setOnInsert": {
            "shortlist_id": f"SL-{uuid.uuid4().hex[:8].upper()}", "created_at": now,
        }},
        upsert=True,
    )
    if merged:
        await db["trainers"].bulk_write([
            UpdateOne(
                {"trainer_id": item["trainer_id"]},
                {"$set": {"match_score": item.get("match_score"), "rank": item["rank"], "updated_at": now}},
            )
            for item in merged
        ], ordered=False)
    result = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0})
    return {"shortlist": result or {}}


def _mail1_retry_eligibility(retry_before: datetime, stale_claim_before: datetime) -> Dict[str, Any]:
    return {"$and": [
        {"$or": [
            {"last_mail_error": {"$exists": True, "$nin": [None, ""]},
             "last_mail_type_attempted": {"$in": ["mail1", "first"]},
             "last_mail_attempted_at": {"$lte": retry_before}},
            {"pipeline_status": {"$in": ["shortlisted", "pending"]},
             "last_mail_attempted_at": {"$exists": False},
             "last_mail_type_attempted": {"$exists": False}},
        ]},
        {"$or": [
            {"mail1_retry_claimed_at": {"$exists": False}},
            {"mail1_retry_claimed_at": None},
            {"mail1_retry_claimed_at": {"$lte": stale_claim_before}},
        ]},
    ]}


@router.get("/internal/mail1-retry-candidates")
async def internal_mail1_retry_candidates(
    retry_before: datetime,
    stale_claim_before: datetime,
    limit: int = Query(default=100, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    eligible = _mail1_retry_eligibility(retry_before, stale_claim_before)
    cursor = db["shortlists"].find(
        {"top_trainers": {"$elemMatch": eligible}},
        {"_id": 0, "requirement_id": 1, "client_email": 1, "client_contact_email": 1, "top_trainers": 1},
    ).limit(limit)
    return {"items": [document async for document in cursor]}


@router.post("/internal/mail1-retry/claim")
async def internal_claim_mail1_retry(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    try:
        requirement_id = str(payload["requirement_id"])
        trainer_id = str(payload["trainer_id"])
        claim_id = str(payload["claim_id"]).strip()
        now = datetime.fromisoformat(str(payload["now"]).replace("Z", "+00:00")).replace(tzinfo=None)
        retry_before = datetime.fromisoformat(str(payload["retry_before"]).replace("Z", "+00:00")).replace(tzinfo=None)
        stale_claim_before = datetime.fromisoformat(str(payload["stale_claim_before"]).replace("Z", "+00:00")).replace(tzinfo=None)
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(422, "Mail 1 retry claim is invalid") from exc
    if not requirement_id.strip() or not trainer_id.strip() or not claim_id:
        raise HTTPException(422, "Mail 1 retry claim is invalid")
    eligible = _mail1_retry_eligibility(retry_before, stale_claim_before)
    claim = await db["shortlists"].find_one_and_update(
        {"requirement_id": requirement_id, "top_trainers": {"$elemMatch": {"trainer_id": trainer_id, **eligible}}},
        {"$set": {
            "top_trainers.$.mail1_retry_claimed_at": now,
            "top_trainers.$.mail1_retry_claim_id": claim_id,
        }},
        projection={"_id": 0, "requirement_id": 1},
    )
    return {"claimed": bool(claim)}


@router.post("/internal/mail1-retry/release")
async def internal_release_mail1_retry(
    payload: Dict[str, str],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    requirement_id = str(payload.get("requirement_id") or "").strip()
    trainer_id = str(payload.get("trainer_id") or "").strip()
    claim_id = str(payload.get("claim_id") or "").strip()
    if not requirement_id or not trainer_id or not claim_id:
        raise HTTPException(422, "Requirement and trainer IDs are required")
    await db["shortlists"].update_one(
        {
            "requirement_id": requirement_id,
            "top_trainers": {"$elemMatch": {"trainer_id": trainer_id, "mail1_retry_claim_id": claim_id}},
        },
        {"$unset": {
            "top_trainers.$.mail1_retry_claimed_at": "",
            "top_trainers.$.mail1_retry_claim_id": "",
        }},
    )
    return {"released": True}


@router.post("/internal/interview-no-show")
async def internal_mark_interview_no_show(
    payload: Dict[str, str],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    requirement_id = str(payload.get("requirement_id") or "").strip()
    trainer_id = str(payload.get("trainer_id") or "").strip()
    if not requirement_id or not trainer_id:
        raise HTTPException(422, "Requirement and trainer IDs are required")
    now = datetime.utcnow()
    result = await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.slot_status": "interview_no_show_awaiting_reply",
            "top_trainers.$.no_show_notice_sent_at": now,
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }},
    )
    return {"updated": bool(result.modified_count), "matched": bool(result.matched_count)}


def _sample_availability_slots() -> str:
    """Return three fresh weekday examples, clearly marked as format only."""
    times = ("10:00 AM to 11:00 AM IST", "2:00 PM to 3:00 PM IST", "11:00 AM to 12:00 PM IST")
    day = datetime.now(LOCAL_TZ).date()
    slots: List[str] = []
    while len(slots) < 3:
        day += timedelta(days=1)
        if day.weekday() < 5:
            slots.append(f"- {day.strftime('%d %b %Y')}, {times[len(slots)]}")
    return "\n".join(slots)


# Mail 1 wording shared by the composer and the send-time checks below.
# The placeholders carry no real dates, so a short "For example:" is enough;
# the slot parser cannot read "[Your available date 1]" as a booked time.
MAIL1_SLOT_REQUEST = (
    "Please share exactly three interview/discussion slot options that work for you, "
    "each with the date, start and end time, and time zone (IST). List one option per line. "
    "These are options for a discussion with the client; no slot is booked until confirmed."
)
MAIL1_SLOT_EXAMPLES = (
    "Format only; replace each placeholder with your actual availability:\n"
    "- [Your available date 1], [time], [time zone]\n"
    "- [Your available date 2], [time], [time zone]\n"
    "- [Your available date 3], [time], [time zone]"
)
MAIL1_OFFER_CONFIRMATION = (
    "Please confirm the offered trainer commercial. "
    "If it doesn't suit you, let us know and we'll review it."
)


def _mail1_greeting(trainer_name: Any) -> str:
    """Hi <first name>, or Hi, when only a placeholder such as "Trainer" is known."""
    words = [
        word.strip(".,") for word in re.sub(r"\s+", " ", str(trainer_name or "")).strip().split(" ")
        if word.strip(".,").lower() not in {"mr", "mrs", "ms", "miss", "dr", "prof"}
    ]
    # Skip leading initials, as in "K. Ravi Kumar".
    first = next((word for word in words if len(word) > 1), words[0] if words else "")
    if not first or "@" in first or first.lower() in {"trainer", "team", "sir", "madam", "there"}:
        return "Hi,"
    return f"Hi {first},"


def _join_mail1_items(items: List[str]) -> str:
    items = [item for item in items if item]
    if len(items) <= 2:
        return " and ".join(items)
    return f"{', '.join(items[:-1])}, and {items[-1]}"

EMAIL_SVC = settings.EMAIL_SERVICE_URL.rstrip("/")
DOC_SVC = settings.DOCUMENT_SERVICE_URL.rstrip("/")
NOTIF_SVC = settings.NOTIFICATION_SERVICE_URL.rstrip("/")
CLIENT_REQUIREMENTS_SVC = settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip("/")


def _client_time_greeting(name: str) -> str:
    clean_name = _clean(name) or "Client"
    hour = datetime.now(LOCAL_TZ).hour
    if hour < 12:
        greeting = "Good morning"
    elif hour < 17:
        greeting = "Good afternoon"
    else:
        greeting = "Good evening"
    return f"{greeting} {clean_name}"
LOCAL_SERVICE_FALLBACKS = {
    "https://email-service:8002": "http://email-service:8002",
    "http://127.0.0.1:8002": "http://email-service:8002",
    "http://core-api:8001": "http://127.0.0.1:8001",
    "https://document-service:8006": "http://document-service:8006",
    "https://notification-service:8003": "http://notification-service:8003",
}
EXCLUDED_TRAINER_STATUSES = {"interested", "confirmed", "declined"}
PIPELINE_VERSION = "trainer-match-microservice-v1"
MIN_TRAINER_DAY_RATE_VISIBLE = 10000
TRAINER_COMMERCIAL_MIN_VISIBLE = 12000
TRAINER_COMMERCIAL_MAX_VISIBLE = 16000
DEFAULT_TRAINER_SHARE = 0.70
CLIENT_COMMERCIAL_MARKUP = 0.30
PROPOSAL_SHORTLIST_COMMERCIAL = "INR 12,000-16,000 per day/session, based on verified experience"
# The client-facing quote uses the trainer rate plus the exact 30% uplift.
PROPOSAL_CLIENT_QUOTE_RANGE = (18200, 19500, 20800)
# A client that explicitly asks for lab costing receives the generated
# workbook during the profile/slot handoff.  Lab tools, setup, access, or a
# local/cloud lab mention do not attach that workbook and must not block the
# handoff.  The workbook uses the client ToC where one was provided, otherwise
# the system-generated ToC; it never mixes trainer commercial margin into the
# lab-cost calculation.
AUTO_ATTACH_LAB_COST_WORKBOOK = True
ACTIVE_PIPELINE_STAGES = {
    "mail1",
    "waiting_reply1",
    "mail1_replied",
    "mail2",
    "waiting_reply2",
    "details_received",
    "mail3",
    "slot_booked",
    "interview_scheduled",
    "selected",
    "toc_requested",
    "toc_received_pending",
    "training_confirmed",
}
# Mail 1 requests exactly three interview/discussion slots. Mail 2 is only the
# single permitted follow-up for a genuinely missing trainer detail.
MAIL2_TYPES = {"mail2", "mail2_followup"}
DETAIL_FOLLOWUP_TYPES = {"mail2_followup"}
CLIENT_COMMERCIAL_MAIL_TYPES = {
    "trainer_commercials_to_client",
    "commercial_details_notification",
}
POSITIVE_REPLY_SIGNALS = (
    "interested",
    "i am interested",
    "i'm interested",
    "available",
    "yes",
    "confirm",
    "okay",
    "ok",
    "fine",
    "share details",
    "send details",
)
NEGATIVE_REPLY_SIGNALS = (
    "not interested",
    "not available",
    "decline",
    "cannot",
    "can't",
    "no",
)


class SendMailRequest(BaseModel):
    requirement_id: str
    trainer_id: Optional[str] = ""
    trainer_ids: Optional[List[str]] = None
    to_email: Optional[str] = ""
    to_name: Optional[str] = ""
    trainer_name: Optional[str] = ""
    mail_type: str = "mail1"
    subject: Optional[str] = ""
    body: Optional[str] = ""
    smtp_config: Optional[Dict[str, Any]] = None


class TocCorrectionRequest(BaseModel):
    requirement_id: str
    trainer_id: str


class GenerateAiMailRequest(BaseModel):
    requirement_id: str
    trainer_id: Optional[str] = ""
    trainer_name: Optional[str] = ""
    mail_type: str = "mail1"
    subject: Optional[str] = ""
    body: Optional[str] = ""


class SendInterviewLinkRequest(BaseModel):
    requirement_id: str
    trainer_id: str
    to_email: Optional[str] = ""
    trainer_name: Optional[str] = ""
    interview_link: str
    interview_date: Optional[str] = ""
    date_time: Optional[str] = ""
    platform: Optional[str] = "Google Meet"
    technology: Optional[str] = ""
    client_email: Optional[str] = ""
    client_name: Optional[str] = ""
    smtp_config: Optional[Dict[str, Any]] = None


class SendClientSlotsRequest(BaseModel):
    requirement_id: str
    trainer_id: str
    slots: List[Dict[str, Any]] = []
    slot_text: Optional[str] = ""
    trainer_details_text: Optional[str] = ""
    trainer_name: Optional[str] = ""
    client_email: Optional[str] = ""
    client_name: Optional[str] = ""
    mail_type: Optional[str] = "mail4"
    smtp_config: Optional[Dict[str, Any]] = None


class PostSelectionLogisticsRequest(BaseModel):
    venue_address: Optional[str] = ""
    venue_maps_url: Optional[str] = ""
    trainer_origin: Optional[str] = ""
    commute_radius_km: Optional[str] = ""
    preferred_travel_mode: Optional[str] = ""
    trainer_ticket_budget_inr: Optional[str] = ""
    trainer_stay_budget_inr: Optional[str] = ""
    client_travel_policy: Optional[str] = ""
    client_stay_policy: Optional[str] = ""
    training_dates: Optional[str] = ""
    delivery_mode: Optional[str] = "Offline"


class CreateTravelBookingTaskRequest(BaseModel):
    """Create a controlled task after a client explicitly asks Clahan to book."""
    client_authorization_text: str
    authorization_source: Optional[str] = "verified_client_logistics_reply"
    ticket_required: bool = True
    hotel_required: bool = False
    preferred_ticket_option: Optional[str] = ""
    preferred_hotel_option: Optional[str] = ""


class ApproveTravelBookingTaskRequest(BaseModel):
    """Record finance review; live travel purchases remain disabled."""
    approved_by: str
    approval_note: Optional[str] = ""


class RecordTravelBookingResultRequest(BaseModel):
    """Record a human agent's completed booking; the agent books outside TrainerSync."""
    booking_reference: str
    ticket_actual_cost_inr: Optional[float] = 0
    hotel_actual_cost_inr: Optional[float] = 0
    receipt_url: Optional[str] = ""
    ticket_or_hotel_document_url: Optional[str] = ""
    itinerary_summary: Optional[str] = ""
    recorded_by: str


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _email_address(value: Any) -> str:
    """Return a stable bare email for idempotency keys and comparisons."""
    raw = _clean(value)
    _display_name, parsed = parseaddr(raw)
    return _clean(parsed or raw).lower()


def _requested_reschedule_date_from_body(value: Any) -> str:
    """Persist the manual client date without guessing a different date."""
    text = _clean(value)
    match = re.search(
        r"\b(?:on|for)\s+(\d{1,2}(?:st|nd|rd|th)?\s+"
        r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\s+\d{4})\b",
        text,
        flags=re.IGNORECASE,
    )
    if match:
        return _clean(match.group(1))
    match = re.search(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})\b", text)
    return _clean(match.group(1)) if match else ""


def _clean_duration_text(value: Any) -> str:
    text = _clean(value)
    text = re.sub(r"(?i)^to\s+be\s*:?\s*(?=\d)", "", text).strip()
    return text


def _client_interview_message(
    *,
    client_name: str,
    trainer_name: str,
    technology: str,
    requirement_id: str,
    interview_date: str,
    platform: str,
    interview_link: str,
) -> Dict[str, str]:
    subject = f"Interview Schedule Confirmation - {technology} | Ref: {requirement_id}"
    date_line = f"Date & Time: {interview_date}\n" if interview_date else ""
    link = _clean(interview_link)
    spoken = client_name if client_name and client_name.lower() not in {"team", "client"} else ""
    greeting = f"Hi {spoken}," if spoken else "Hi,"
    body = (
        f"{greeting}\n\n"
        f"The interview for the shortlisted {technology} trainer is confirmed.\n\n"
        "Interview Details:\n"
        f"{date_line}"
        f"Platform: {platform or 'Google Meet'}\n"
        f"Meeting Link: {link}\n\n"
        "Please join on time and let us know if any change is required.\n\n"
        "Thanks,\n"
        "Annapurna U.\n"
        "Clahan Technologies"
    )
    return {"subject": subject, "body": body}


def _is_mail_quota_error(value: Any) -> bool:
    text = str(value or "").lower()
    return any(marker in text for marker in (
        "daily user sending limit exceeded",
        "user-rate limit exceeded",
        "ratelimitexceeded",
        "mail sending",
        "gmail sending quota exceeded",
    ))


def _as_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, list):
        raw = value
    elif isinstance(value, (tuple, set)):
        raw = list(value)
    elif isinstance(value, str):
        raw = re.split(r",|;|\n|\|", value)
    else:
        raw = [value]
    cleaned: List[str] = []
    seen = set()
    for item in raw:
        text = _clean(item)
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            cleaned.append(text)
    return cleaned


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value in (None, ""):
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _round_commercial_amount(value: Any) -> int:
    numeric = _safe_float(value, 0)
    if numeric <= 0:
        return 0
    # The approved trainer amount is an exact 70% share, not a rounded offer.
    return int(round(numeric))


def _trainer_visible_commercial_amount(value: Any) -> int:
    # Preserve the calculated commercial.  The historic 12k–15k display cap
    # made high-value and longer engagements appear as INR 15,000/day.
    return _round_commercial_amount(value)


def _money_to_int(raw_amount: Any, suffix: str = "") -> int:
    amount = _safe_float(str(raw_amount or "").replace(",", ""), 0)
    suffix = str(suffix or "").lower()
    if suffix in {"k", "thousand"}:
        amount *= 1000
    elif suffix in {"lakh", "lakhs"}:
        amount *= 100000
    return int(round(amount))


def _commercial_amounts_from_text(text: Any) -> List[int]:
    raw = _clean(text)
    if not raw:
        return []
    rupee = re.escape(chr(0x20B9))
    amounts: List[int] = []
    range_pattern = (
        rf"(?:INR|Rs\.?|{rupee}|commercials?|rates?|charges?|fees?|cost|quote|quoted)?\D{{0,30}}"
        r"([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?\s*(?:-|to|–|—)\s*"
        r"([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?"
    )
    patterns = [
        (rf"(?:INR|Rs\.?|{rupee})\s*([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?", False),
        (r"\b(?:commercials?|rates?|charges?|fees?|cost|quote|quoted)\b\D{0,80}([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?", False),
        (r"([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?\s*(?:/-)?\s*(?:per\s*(?:day|session|hour|hr)|/day|/session|/hour|/hr)", True),
    ]
    contextual_line = re.compile(r"\b(?:commercials?|rates?|charges?|fees?|cost|quote|quoted)\b", flags=re.IGNORECASE)
    for line in raw.splitlines():
        line_has_money_context = bool(contextual_line.search(line))
        for match in re.finditer(range_pattern, line, flags=re.IGNORECASE):
            suffix = match.group(4) or match.group(2)
            for raw_amount, raw_suffix in ((match.group(1), suffix), (match.group(3), suffix)):
                amount = _money_to_int(raw_amount, raw_suffix)
                if amount >= 1000 and amount not in amounts:
                    amounts.append(amount)
        for pattern, requires_context in patterns:
            for match in re.finditer(pattern, line, flags=re.IGNORECASE):
                if requires_context and not line_has_money_context:
                    continue
                amount = _money_to_int(match.group(1), match.group(2) if len(match.groups()) > 1 else "")
                if amount >= 1000 and amount not in amounts:
                    amounts.append(amount)
    return amounts


def _trainer_mail1_commercial_text(requirement: Dict[str, Any]) -> str:
    if _is_shortlist_proposal_requirement(requirement):
        offer = _shortlist_proposal_offer(requirement)
        days = offer["days"]
        if days:
            return f"INR {offer['trainer_daily_rate']:,.0f} per training day x {days:g} training days = INR {offer['trainer_amount']:,.0f} total commercial, inclusive of applicable TDS"
        return f"INR {offer['trainer_daily_rate']:,.0f} per training day, inclusive of applicable TDS"
    from shared.commercial_policy import trainer_commercial_text
    return trainer_commercial_text(requirement)


def _is_shortlist_proposal_requirement(requirement: Dict[str, Any]) -> bool:
    """The fixed ₹12k–₹14k policy is exclusive to the Shortlist proposal page."""
    if _has_explicit_proposal_intent(requirement):
        return True
    flow_value = _clean(
        requirement.get("batch_flow") or requirement.get("batch_type") or requirement.get("requirement_type")
    ).lower()
    if "proposal" in flow_value:
        return True
    if "confirmed" in flow_value:
        return False
    target = _clean(requirement.get("pipeline_target") or requirement.get("pipeline_page")).lower().strip("/")
    return target == "shortlist"


def _shortlist_proposal_offer(requirement: Dict[str, Any]) -> Dict[str, Any]:
    """Experience-based Shortlist offer; explicit Clahan rate/tier takes priority."""
    from shared.commercial_policy import shortlist_proposal_offer
    offer = shortlist_proposal_offer(requirement)
    return {
        "trainer_daily_rate": offer["trainer_daily_rate"],
        "trainer_amount": offer["trainer_amount"],
        "client_amount": offer["client_amount"],
        "days": offer["days"],
        "basis": offer["basis"],
    }


def _client_mail1_budget_text(requirement: Dict[str, Any]) -> str:
    """Return the recorded client commercial without asking the trainer to quote."""
    from shared.commercial_policy import client_stated_commercial_text
    return client_stated_commercial_text(requirement)


def _trainer_mail1_commercial_section(requirement: Dict[str, Any], trainer=None) -> List[str]:
    """Confirmed Mail 1 shows the client commercial. Proposal Mail 1 shows the trainer offer."""
    if not _is_proposal_requirement(requirement):
        client_commercial = _client_mail1_budget_text(requirement)
        if client_commercial:
            return [f"- Client commercial: {client_commercial}"]
        return []
    lines: List[str] = []
    offer_requirement = dict(requirement)
    for key in (
        "clahan_offer_per_day", "clahan_skill_tier", "experience_years",
        "experience_raw", "resume", "combined_text", "summary",
    ):
        if (trainer or {}).get(key) is not None:
            offer_requirement[key] = trainer[key]
    trainer_allocation = _trainer_mail1_commercial_text(offer_requirement)
    if trainer_allocation:
        lines.append(f"- Offered trainer commercial: {trainer_allocation}")
    elif _is_shortlist_proposal_requirement(requirement):
        # A proposal commonly has no client budget or final duration yet.
        # Still give the trainer the approved engagement range so Mail 1 is
        # commercially meaningful, while keeping the client quote and margin
        # strictly internal.
        lines.append(
            "- Offered trainer commercial: "
            "INR 12,000-16,000 "
            "per day/session, inclusive of applicable TDS"
        )
    return lines


def _strip_confirmed_trainer_offer_confirmation(body: str, requirement: Dict[str, Any]) -> str:
    """Confirmed Mail 1 must not ask the trainer to accept the 70% share."""
    if _is_proposal_requirement(requirement):
        return body
    text = re.sub(
        r"(?im)^.*please confirm the offered (?:trainer )?commercials?.*(?:\n|$)",
        "",
        body or "",
    )
    text = re.sub(r"(?im)^.*offered trainer commercial:.*(?:\n|$)", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _ensure_trainer_mail1_commercial_section(body: str, requirement: Dict[str, Any], trainer=None) -> str:
    """Keep AI Mail 1 factual when it omits the recorded commercial lines."""
    section = _trainer_mail1_commercial_section(requirement, trainer)
    if not section:
        return _strip_confirmed_trainer_offer_confirmation(body, requirement)
    text = _clean(body)
    line = section[0]
    if re.search(r"(?im)^.*(?:offered trainer commercial|client commercial):.*$", text):
        text = re.sub(
            r"(?im)^.*(?:offered trainer commercial|client commercial):.*$",
            lambda _: line,
            text,
            count=1,
        )
        return _strip_confirmed_trainer_offer_confirmation(text, requirement)
    marker = "Please let us know whether you are available"
    insert = "\n".join(section) + "\n\n"
    if marker in text:
        text = text.replace(marker, insert + marker, 1)
    else:
        text = f"{text.rstrip()}\n\n{insert.rstrip()}"
    return _strip_confirmed_trainer_offer_confirmation(text, requirement)


def _append_missing_offer_confirmation(body: str, requirement: Dict[str, Any], trainer=None) -> str:
    """Ensure a proposal Mail 1 asks the trainer to confirm an actual offer once."""
    if not _is_proposal_requirement(requirement):
        return body
    section = _trainer_mail1_commercial_section(requirement, trainer)
    if not section:
        return body
    text = _ensure_trainer_mail1_commercial_section(body, requirement, trainer)
    if re.search(r"\bplease\s+confirm\s+the\s+offered\b", text, re.I):
        return text
    return f"{text.rstrip()}\n\n{MAIL1_OFFER_CONFIRMATION}"


def _replace_trainer_mail1_commercial(body: str, requirement: Dict[str, Any]) -> str:
    commercial_text = _trainer_mail1_commercial_text(requirement)
    if not commercial_text:
        return body
    line = f"Commercials/Budget: {commercial_text}"
    if re.search(r"(?im)^Commercials/Budget:\s*.*$", body or ""):
        return re.sub(r"(?im)^Commercials/Budget:\s*.*$", line, body or "")
    if "Training Details:" in (body or ""):
        return (body or "").replace("Training Details:", f"Training Details:\n\n{line}", 1)
    return f"{(body or '').rstrip()}\n\n{line}"


def _mail1_requested_items(requirement: Dict[str, Any]) -> List[str]:
    source = " ".join(
        _clean(value).lower()
        for value in (
            requirement.get("client_requirement_text"),
            requirement.get("requirement_text"),
            requirement.get("description"),
            (requirement.get("metadata") or {}).get("original_body"),
            " ".join(requirement.get("requested_details") or (requirement.get("extracted") or {}).get("requested_details") or []),
        )
        if _clean(value)
    )
    toc_label = (
        "Detailed day-wise ToC/course agenda"
        if any(term in source for term in ("day-wise", "day wise", "detailed", "topics and subtopics"))
        else "ToC/course agenda"
    )
    commercial_label = (
        "Commercials for the complete training engagement"
        if re.search(r"commercials?.{0,40}(?:complete|entire|total)|(?:complete|entire|total).{0,40}commercials?", source)
        else "Commercial expectation per hour/day"
    )
    checks = [
        ("Updated trainer profile/CV", ("cv", "resume", "profile")),
        ("LinkedIn profile", ("linkedin", "linked in")),
        (f"Relevant {(_clean(requirement.get('domain')) or _clean(requirement.get('technology')) or 'technology')} corporate training experience", ("training experience", "relevant experience", "corporate training experience")),
        ("Availability for the specified dates and timings", ("availability", "available", "slots")),
        (toc_label, ("toc", "table of contents", "agenda", "course outline", "proposal")),
        ("Day-wise hands-on lab plan", ("lab plan", "hands-on lab", "hands on lab")),
        (commercial_label, ("commercial", "budget", "rate", "charges", "cost")),
        ("Relevant certifications", ("certification", "certifications", "certified")),
    ]
    profile_source = re.sub(r"linked\s*in\s+profile", "linkedin", source)
    items = [label for label, needles in checks if any(
        needle in (profile_source if label == "Updated trainer profile/CV" else source)
        for needle in needles
    )]
    # These deliverables belong to Clahan in both proposal and confirmed flows.
    items = [item for item in items if not any(term in item.lower() for term in (
        "toc", "course agenda", "day-wise", "commercial", "lab plan", "lab cost",
    ))]
    toc_action = _clean(requirement.get("toc_action") or (requirement.get("extracted") or {}).get("toc_action")).lower()
    scope_attached = bool(requirement.get("scope_attached") or (requirement.get("extracted") or {}).get("scope_attached"))
    if toc_action == "generate_by_clahan" and not scope_attached:
        items = [
            item for item in items
            if not any(term in item.lower() for term in ("toc", "course agenda", "day-wise"))
        ]
    flow_value = _clean(
        requirement.get("batch_flow") or requirement.get("batch_type") or requirement.get("requirement_type")
    ).lower()
    if "proposal" in flow_value:
        # The proposal trainer mail contains only the profile information the
        # client requested.  ToC and lab-cost are created by Clahan, and the
        # displayed commercial range is an offer, never a trainer quote request.
        managed_terms = (
            "commercial", "toc", "course agenda", "day-wise", "lab plan", "lab support", "lab cost",
            "experience", "current location",
        )
        items = [item for item in items if not any(term in item.lower() for term in managed_terms)]
    return items or ["Updated trainer profile/CV", "LinkedIn profile", "Availability"]


def _mail1_source_value(requirement: Dict[str, Any], label_pattern: str) -> str:
    source = _client_requirement_text(requirement)
    match = re.search(rf"(?im)^\s*(?:{label_pattern})\s*:\s*([^\r\n]+)", source)
    return _clean(match.group(1)).strip("* ") if match else ""


def _trainer_has_verified_detail(trainer: Dict[str, Any], detail: str) -> bool:
    """Return whether the requested item is already available in our trainer record."""
    detail = detail.lower()
    profile_text = " ".join(_clean(trainer.get(key)) for key in (
        "resume_text", "resume_summary", "resume", "profile", "profile_summary", "bio", "summary",
    )).strip()
    if detail == "profile":
        return bool(
            profile_text
            or _clean(trainer.get("resume_url"))
            or _clean(trainer.get("resume_link"))
            or _clean(trainer.get("cv_url"))
            or _clean(trainer.get("cv_link"))
            or _clean(trainer.get("resume_filename"))
            or _clean(trainer.get("source_file"))
        )
    if detail == "linkedin":
        return any(linkedin_profile_url(trainer.get(key)) for key in ("linkedin", "linkedin_url", "linkedin_profile"))
    if detail == "experience":
        return bool(
            _safe_float(trainer.get("experience_years"), 0) > 0
            or _clean(trainer.get("experience"))
            or _clean(trainer.get("experience_summary"))
            or profile_text
        )
    if detail == "commercial":
        return any(_safe_float(trainer.get(key), 0) > 0 for key in (
            "commercial_amount", "commercial_rate", "day_rate", "rate_per_day", "per_day_rate", "rate",
        ))
    return False


def _proposal_slot_request_flow(requirement: Dict[str, Any]) -> bool:
    """Use proposal intent for slot requests without overriding page-flow routing."""
    flow_value = _clean(
        requirement.get("batch_flow")
        or requirement.get("batch_type")
        or requirement.get("requirement_type")
    ).lower()
    return "proposal" in flow_value or _is_proposal_requirement(requirement)


def _is_affirmative_availability_reply(trainer: Dict[str, Any]) -> bool:
    """Treat a bare affirmative on a proposal as interest, not dated availability."""
    availability = "\n".join(
        _clean(trainer.get(key))
        for key in (
            "availability", "available_dates", "availability_text", "slot_reply_text", "slots",
            "mail1_reply_text", "reply_text", "last_reply_snippet", "details_reply_text",
        )
        if _clean(trainer.get(key))
    )
    if not availability or _dated_slot_option_count(availability):
        return False
    return bool(re.fullmatch(
        r"(?:yes|yeah|yep|okay|ok|confirmed|available|interested|yes,?\s*(?:i am|i'm)?\s*interested)[.!\s]*",
        availability,
        flags=re.IGNORECASE,
    ))


def _trainer_missing_followup_details(trainer: Dict[str, Any], requirement: Dict[str, Any]) -> List[str]:
    """Return only details the platform cannot already source from the trainer record."""
    requested = _mail1_requested_items(requirement)
    missing: List[str] = []
    profile_text = " ".join(_clean(trainer.get(key)) for key in (
        "resume_text", "resume_summary", "resume", "profile", "profile_summary", "bio", "summary",
    )).strip()
    availability = "\n".join(
        _clean(trainer.get(key))
        for key in (
            "availability", "available_dates", "availability_text", "slot_reply_text", "slots",
            "mail1_reply_text", "reply_text", "last_reply_snippet", "details_reply_text",
        )
        if _clean(trainer.get(key))
    )

    commercial_only_reply = _is_affirmative_availability_reply(trainer)
    for item in requested:
        label = item.lower()
        if "availability" in label or "slot" in label:
            if commercial_only_reply:
                missing.append("Exactly three interview/discussion slots (date, time, and time zone)")
            elif not availability:
                missing.append("Exactly three interview/discussion slots (date, time, and time zone)")
        elif "linkedin" in label or "linked in" in label:
            if not _trainer_has_verified_detail(trainer, "linkedin"):
                missing.append("LinkedIn profile")
        elif ("profile" in label or "cv" in label or "resume" in label) and not _trainer_has_verified_detail(trainer, "profile"):
            missing.append("Updated trainer profile/CV")
        elif any(term in label for term in ("experience", "employment", "work history")) and not _trainer_has_verified_detail(trainer, "experience"):
            missing.append("Relevant corporate training experience")
        elif any(term in label for term in ("certification", "certificate", "graduation", "degree", "education")):
            supplied = _clean(trainer.get("certifications") or trainer.get("education") or trainer.get("qualification"))
            if not supplied:
                missing.append("Requested education/certification evidence")
        # Commercials are platform-calculated and are never requested again.

    # Mail 1 asks for exactly three dated slots. One follow-up covers that gap
    # after an interested reply, the same way a missing CV or LinkedIn URL does.
    # Stored profile, LinkedIn, or availability is not that reply, so those
    # checks must not grow an extra slot request.
    reply_text = _clean(
        trainer.get("mail1_reply_text")
        or trainer.get("reply_text")
        or trainer.get("last_reply_snippet")
        or trainer.get("details_reply_text")
    )
    slot_reply = _clean(
        trainer.get("slot_reply_text")
        or trainer.get("pending_slot_reply_text")
    )
    sentiment = _clean(trainer.get("reply_sentiment")).lower()
    status = _clean(trainer.get("pipeline_status")).lower()
    declined = bool(re.search(r"\b(?:not|no)\b.{0,40}\binterested\b", reply_text, flags=re.IGNORECASE))
    interested_reply = (
        not declined
        and (
            status == "mail1_replied"
            or sentiment == "positive"
            or bool(re.search(r"\b(?:i am interested|i'm interested|interested)\b", reply_text, flags=re.IGNORECASE))
            or bool(slot_reply)
        )
    )
    if interested_reply:
        sources = [part for part in (slot_reply, reply_text, availability) if part]
        counts = [_dated_slot_option_count(part) for part in sources]
        combined = _dated_slot_option_count("\n".join(sources)) if sources else 0
        already_requested = any("slot" in item.lower() for item in missing)
        if 3 not in counts and combined != 3 and not already_requested:
            requested_slots = any("availability" in item.lower() or "slot" in item.lower() for item in requested)
            missing.append(
                "Exactly three interview/discussion slots (date, time, and time zone)"
                if requested_slots
                else "Exactly three dated interview/discussion slots (date, time, and time zone)"
            )

    return list(dict.fromkeys(missing))


def _clean_confirmed_mail1_body(trainer_name: str, requirement: Dict[str, Any], domain: str, trainer: Optional[Dict[str, Any]] = None) -> str:
    if domain.lower() == "devops":
        domain = "DevOps"
    duration = _clean_duration_text(
        requirement.get("duration_text")
        or requirement.get("duration")
        or (f"{requirement.get('duration_days')} Days" if requirement.get("duration_days") else "")
        or (f"{requirement.get('duration_hours')} Hours" if requirement.get("duration_hours") else "")
    )
    dates = _clean(
        requirement.get("training_dates")
        or requirement.get("preferred_dates")
        or requirement.get("dates")
        or requirement.get("date_time_text")
        or requirement.get("timeline")
        or requirement.get("schedule")
        or requirement.get("training_schedule")
        or " to ".join(part for part in [requirement.get("timeline_start"), requirement.get("timeline_end")] if part)
    )
    mode = _clean(requirement.get("mode") or requirement.get("training_mode") or requirement.get("delivery_mode"))
    participants = _clean(requirement.get("participant_count") or requirement.get("participants"))
    audience = _clean(requirement.get("audience_level") or requirement.get("participant_level") or _mail1_source_value(requirement, r"audience"))
    location = _clean(requirement.get("preferred_location") or requirement.get("location") or _mail1_source_value(requirement, r"location"))
    training_time = _clean(requirement.get("training_time") or requirement.get("timing") or requirement.get("session_timing") or _mail1_source_value(requirement, r"training\s+time|timings?"))
    hands_on_lab = _clean(requirement.get("hands_on_lab") or _mail1_source_value(requirement, r"hands[-\s]?on\s+lab|lab\s+duration"))
    required_skills = requirement.get("required_skills") or requirement.get("skills") or []
    if isinstance(required_skills, str):
        required_skills = [item.strip() for item in re.split(r"[,;/]+", required_skills) if item.strip()]
    skills = [
        _clean(item) for item in required_skills
        if _clean(item) and _clean(item).lower() != domain.lower()
    ]
    technology_detail = domain + (f" including {', '.join(dict.fromkeys(skills[:6]))}" if skills else "")
    details = [f"- Technology: {technology_detail}"]
    is_proposal = _proposal_slot_request_flow(requirement)
    if audience:
        details.append(f"- Audience: {audience}")
    if location:
        details.append(f"- Location: {location}")
    if dates:
        details.append(f"- Training dates: {dates}")
    if duration:
        details.append(f"- Duration: {duration}")
    if training_time:
        details.append(f"- Training time: {training_time}")
    if hands_on_lab:
        details.append(f"- Hands-on lab: {hands_on_lab}")
    if mode:
        details.append(f"- Mode: {mode}")
    if participants:
        details.append(f"- Participants: {participants}")
    for label, key, source_label in (
        ("Total sessions", "total_sessions", r"total\s+sessions"),
        ("Duration per session", "duration_per_session", r"duration\s+per\s+session"),
        ("Total training hours", "total_training_hours", r"total\s+training\s+hours"),
    ):
        value = _clean(requirement.get(key) or _mail1_source_value(requirement, source_label))
        if label == "Total training hours" and not value:
            hours = requirement.get("duration_hours")
            value = _clean(hours) if hours not in (None, "", 0) else ""
        if value:
            details.append(f"- {label}: {value}")
    details.extend(_trainer_mail1_commercial_section(requirement, trainer))
    requested_items = _mail1_requested_items(requirement)
    trainer = trainer or {}
    selected = []
    for label, needle in [
        ("updated profile", "profile"),
        (f"relevant {domain} experience", "experience"),
        ("day-wise TOC", "toc"),
    ]:
        if any(needle in item.lower() for item in requested_items):
            selected.append(label)
    # The reviewed profile is already available for the client handoff; asking
    # the trainer to send it again is unnecessary. Only request it when absent.
    explicit_profile = re.search(r"\b(?:trainer profile|updated profile|resume|cv)\b", document_request_text(requirement), re.I)
    if _profile_text(trainer) and not explicit_profile:
        selected = [item for item in selected if "profile" not in item.lower()]
    if "day-wise TOC" in selected:
        selected = [item for item in selected if item.lower() != "toc"]
    if not selected:
        selected = [] if _profile_text(trainer) else ["updated profile"]
        selected.append(f"relevant {domain} experience")
    selected = [
        item for item in selected
        if not (
            ("linkedin" in item.lower() and _trainer_has_verified_detail(trainer, "linkedin"))
            or ("experience" in item.lower() and _trainer_has_verified_detail(trainer, "experience"))
            # Commercial is a Clahan-controlled calculation. It is never
            # requested from a trainer in Mail 1.
            or "commercial" in item.lower()
        )
    ]
    selected = [
        "updated CV" if "profile" in item.lower() else item
        for item in selected
    ]
    if any('linkedin' in item.lower() for item in requested_items) and not _trainer_has_verified_detail(trainer, 'linkedin'):
        selected.append('LinkedIn profile')
    if any('certification' in item.lower() for item in requested_items) and not trainer.get('certifications'):
        selected.append('relevant certifications, if any')
    selected.extend(requested_documents(requirement))
    ask = _join_mail1_items(list(dict.fromkeys(selected)))
    availability = (
        "tentative availability for the proposed engagement"
        if is_proposal else "availability for this schedule"
    )
    request_line = (
        f"Please confirm that you can deliver this training, share your {ask}, and provide your {availability} "
        "in the three slot options below.\n\n"
        if ask else
        f"Please confirm that you can deliver this training and provide your {availability} "
        "in the three slot options below.\n\n"
    )
    # Commercials are deliberately not requested here. Clahan calculates the
    # trainer commercial: a proposal shows the offer for the trainer to
    # confirm, and a confirmed batch shows the client commercial for context.
    if is_proposal:
        commercial_offer = _trainer_mail1_commercial_section(requirement, trainer)
        commercial_request = (
            f"{MAIL1_OFFER_CONFIRMATION}\n\n"
            if commercial_offer else
            "We'll share the approved trainer commercial based on your skill level.\n\n"
        )
    else:
        # The client commercial is shown for context. It is not a trainer offer
        # and Mail 1 must not ask the trainer to confirm the 70% share.
        commercial_request = ""
    slot_request = (
        f"{MAIL1_SLOT_REQUEST}\n"
        f"{MAIL1_SLOT_EXAMPLES}\n\n"
        "Once a slot is confirmed, we'll send you the meeting invite.\n\n"
    )
    introduction = (
        "We're reaching out about a proposed corporate training engagement."
        if is_proposal else
        "We're reaching out about a confirmed client training requirement."
    )
    return (
        f"{_mail1_greeting(trainer_name)}\n\n"
        "Hope you are doing well.\n\n"
        f"{introduction}\n\n"
        "Training details:\n\n"
        f"{chr(10).join(details)}\n\n"
        f"{request_line}"
        f"{commercial_request}"
        f"{slot_request}"
        "Regards,\n"
        "Clahan Technologies"
    )


def _trainer_mail2_followup_body(
    trainer_name: str,
    requirement: Dict[str, Any],
    domain: str,
    missing_items: List[str],
) -> str:
    """The only permitted follow-up: ask solely for verified missing items."""
    technology = domain or _clean(requirement.get("technology_needed") or requirement.get("domain")) or "training"
    items = [f"- {item}" for item in missing_items if _clean(item)]
    if not items:
        raise ValueError("Mail 2 requires at least one verified missing trainer detail")
    return (
        f"Hi {trainer_name or 'Trainer'},\n\n"
        "Thank you for your response.\n\n"
        f"For the {technology} training requirement, please share only the following outstanding item(s):\n\n"
        f"{chr(10).join(items)}\n\n"
        "You do not need to resend any information already shared. Once this is available, we will proceed with the next coordination step.\n\n"
        "Regards,\n"
        "Clahan Technologies"
    )


def _has_raw_client_mail_leak(body: str) -> bool:
    text = _clean(body).lower()
    return any(marker in text for marker in (
        "requirement snapshot",
        "client requirement details",
        "appears aligned with your profile",
        "dear team,\nwe have",
    ))


def _client_requirement_text(requirement: Dict[str, Any]) -> str:
    metadata = requirement.get("metadata") or {}
    return _clean(
        requirement.get("requirement_source_text")
        or metadata.get("requirement_source_text")
        or requirement.get("client_requirement_text")
        or metadata.get("original_body")
        or requirement.get("original_body")
        or requirement.get("requirement_text")
        or requirement.get("description")
    )


def _trainer_slot_mail_toc_text(requirement: Dict[str, Any], trainer: Dict[str, Any], technology: str) -> str:
    toc_text = _clean(
        trainer.get("toc_reply_text")
        or trainer.get("toc_text")
        or trainer.get("toc")
        or trainer.get("course_agenda")
        or trainer.get("agenda")
    )
    if toc_text:
        return toc_text[:1200].strip()
    source_topics = (
        requirement.get("topics")
        or requirement.get("scope")
        or requirement.get("requested_topics")
        or (requirement.get("extracted") or {}).get("topics")
        or trainer.get("skills")
        or []
    )
    if isinstance(source_topics, str):
        topics = [part.strip(" -") for part in re.split(r"[,;\n]+", source_topics) if part.strip(" -")]
    elif isinstance(source_topics, list):
        topics = [_clean(item) for item in source_topics if _clean(item)]
    else:
        topics = []
    topics = topics[:8] or [technology]
    return "\n".join(f"- {item}" for item in topics)


def _trainer_commercial_amounts(trainer: Any) -> List[int]:
    if not isinstance(trainer, dict):
        return _commercial_amounts_from_text(trainer)
    amounts: List[int] = []
    for key in (
        "commercial_amount",
        "commercial_rate",
        "quoted_amount",
        "quoted_rate",
        "day_rate",
        "rate",
        "trainer_target_rate",
    ):
        amount = _money_to_int(trainer.get(key))
        if amount >= 1000 and amount not in amounts:
            amounts.append(amount)
    for key in (
        "commercials",
        "commercial_text",
        "commercial_details",
        "reply_text",
        "last_reply_snippet",
    ):
        for amount in _commercial_amounts_from_text(trainer.get(key)):
            if amount not in amounts:
                amounts.append(amount)
    return amounts


def _is_positive_reply_doc(reply: Dict[str, Any]) -> bool:
    sentiment = _clean(reply.get("sentiment") or reply.get("reply_sentiment")).lower()
    action = _clean(reply.get("action")).lower()
    scenario = _clean(reply.get("office_mail_category") or reply.get("scenario")).lower()
    if sentiment == "positive" or action == "mark_interested":
        return True
    if scenario in {"trainer_details_sent", "trainer_commercials_sent"}:
        return True
    text = _clean(reply.get("body") or reply.get("body_snippet") or reply.get("reply_text")).lower()
    if any(signal in text for signal in NEGATIVE_REPLY_SIGNALS):
        return False
    return any(signal in text for signal in POSITIVE_REPLY_SIGNALS)


def _client_email_from_requirement(requirement: Dict[str, Any], shortlist: Dict[str, Any]) -> str:
    return _clean(
        requirement.get("client_email")
        or requirement.get("email")
        or shortlist.get("client_email")
        or shortlist.get("client_contact_email")
    )


def _has_explicit_proposal_intent(requirement: Dict[str, Any]) -> bool:
    metadata = requirement.get("metadata") if isinstance(requirement.get("metadata"), dict) else {}
    intent = " ".join(_clean(value) for value in (
        requirement.get("client_requirement_text"), requirement.get("client_request"),
        requirement.get("original_body"), requirement.get("subject"),
        metadata.get("original_body"), metadata.get("original_subject"),
    )).lower()
    if any(signal in intent for signal in (
        "confirmed training", "training confirmed", "program confirmation",
        "purchase order", "purchase order no", "po no", "po number",
    )):
        return False
    return any(signal in intent for signal in (
        "proposal", "trainer options", "suitable trainer", "share profiles",
        "trainer profile", "trainer profiles", "quotation", "quote",
    ))


def _is_proposal_requirement(requirement: Dict[str, Any]) -> bool:
    # A present pipeline_page is the list membership source. When it is
    # absent, preserve explicit batch flow and client intent before using the
    # legacy pipeline_target fallback.
    page = _clean(requirement.get("pipeline_page")).lower().strip("/")
    if page in {"shortlist", "shortlist1"}:
        return page == "shortlist"
    if page in {"linkedin-pipeline", "linkedin_pipeline"}:
        return False
    if _has_explicit_proposal_intent(requirement):
        return True
    flow_value = _clean(
        requirement.get("batch_flow")
        or requirement.get("batch_type")
        or requirement.get("requirement_type")
    ).lower()
    if "proposal" in flow_value:
        return True
    if "confirmed" in flow_value:
        return False
    target = _clean(requirement.get("pipeline_target")).lower().strip("/")
    if target in {"shortlist", "shortlist1"}:
        return target == "shortlist"
    # Explicit workflow classification is authoritative.  Client prose such
    # as "upcoming corporate training" must not downgrade a confirmed batch
    # and suppress the mandatory Mail 1 ToC attachment.
    if "confirmed" in flow_value:
        return False
    request_text = _client_requirement_text(requirement).lower()
    return any(marker in request_text for marker in (
        "mode: to be confirmed",
        "duration: to be confirmed",
        "location: to be confirmed",
        "upcoming corporate training",
        "immediate requirement",
    ))


def _proposal_client_commercial_section(requirement: Dict[str, Any], trainer=None) -> str:
    """Build client-facing proposal prices without exposing internal pricing."""
    if not _is_proposal_requirement(requirement):
        return ""
    if _is_shortlist_proposal_requirement(requirement):
        offer_requirement = dict(requirement)
        offer_requirement.update({key: value for key, value in (trainer or {}).items() if key in {
            "clahan_skill_tier", "clahan_offer_per_day", "experience_years",
            "experience_raw", "resume", "combined_text", "summary",
        }})
        offer = _shortlist_proposal_offer(offer_requirement)
    else:
        from shared.commercial_policy import proposal_offer
        offer = proposal_offer(requirement, trainer)
    lines = ["Commercials for your review:", f"- INR {offer['client_amount']:,.0f} {offer['basis']}"]
    lab_total = _client_lab_quote_total(requirement)
    if lab_total:
        lines.append(f"- Lab cost: INR {lab_total:,.0f} total commercial")
    return "\n".join(lines) + "\n\n"


def _client_lab_quote_total(requirement: Dict[str, Any]) -> int:
    """Return only the client-facing lab total, applying Clahan's 30% uplift to raw costs."""
    client_total = _safe_float(requirement.get("client_lab_cost_total"), 0)
    if client_total > 0:
        return int(round(client_total))
    raw_total = next((
        _safe_float(requirement.get(key), 0)
        for key in ("lab_cost_total", "lab_cost_estimate_total")
        if _safe_float(requirement.get(key), 0) > 0
    ), 0)
    return int(round(raw_total * 1.30)) if raw_total > 0 else 0


def _client_commercial_message(
    requirement: Dict[str, Any],
    shortlist: Dict[str, Any],
    trainer: Dict[str, Any],
    amounts: List[int],
) -> Dict[str, str]:
    technology = _clean(
        requirement.get("technology_needed")
        or requirement.get("technology")
        or requirement.get("domain")
        or shortlist.get("technology_needed")
        or "training"
    )
    client_name = _clean(requirement.get("client_name") or requirement.get("client_company") or shortlist.get("client_name")) or "Client"
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name")) or "Trainer"
    from shared.commercial_policy import margin_percent, proposal_offer
    client_amounts = sorted({round(amount / (1 - margin_percent(requirement) / 100), 2) for amount in amounts})
    duration_days = _safe_int(
        requirement.get("duration_days")
        or requirement.get("commercial_working_days")
        or requirement.get("number_of_days"),
        0,
    )
    rate_lines_list = []
    for amount in client_amounts:
        line = f"- INR {amount:,.0f} per day/session"
        if duration_days > 1:
            line += f" x {duration_days} days = INR {amount * duration_days:,.0f} total"
        rate_lines_list.append(line)
    rate_lines = "\n".join(rate_lines_list)
    if _is_proposal_requirement(requirement):
        if _is_shortlist_proposal_requirement(requirement):
            offer_requirement = dict(requirement)
            offer_requirement.update({key: value for key, value in trainer.items() if key in {
                "clahan_skill_tier", "clahan_offer_per_day", "experience_years",
                "experience_raw", "resume", "combined_text", "summary",
            }})
            offer = _shortlist_proposal_offer(offer_requirement)
        else:
            offer = proposal_offer(requirement, trainer)
        rate_lines = f"- INR {offer['client_amount']:,.2f} {offer['basis']}"
    lab_total = _client_lab_quote_total(requirement)
    lab_line = f"\n- Lab cost: INR {lab_total:,.0f} total commercial" if lab_total else ""
    subject = f"Shortlisted Trainer Profile - {technology}"
    body = (
        f"{_client_time_greeting(client_name)},\n\n"
        f"Trainer {trainer_name} has shared the required details and commercials for the {technology} requirement.\n\n"
        "Trainer Summary:\n"
        f"- Trainer: {trainer_name}\n"
        f"- Technology: {technology}\n\n"
        "Commercials for your review:\n"
        f"{rate_lines}{lab_line}\n\n"
        "Please review and let us know if we should go ahead with this trainer.\n\n"
        "Thanks,\nAnnapurna U.\nClahan Technologies"
    )
    return {"subject": subject, "body": body}


def _trainer_interview_message(
    *,
    trainer_name: str,
    technology: str,
    requirement_id: str,
    interview_date: str,
    platform: str,
    interview_link: str,
) -> Dict[str, str]:
    subject = f"Interview Schedule Confirmation - {technology} | Ref: {requirement_id}"
    date_line = f"Date & Time: {interview_date}\n" if interview_date else ""
    body = (
        f"Dear {trainer_name or 'Trainer'},\n\n"
        f"Your discussion for the {technology} training is confirmed.\n\n"
        "Interview Details:\n"
        f"{date_line}"
        f"Platform: {platform or 'Google Meet'}\n"
        f"Meeting Link: {_clean(interview_link)}\n\n"
        "Please join at the scheduled time and let us know promptly if you need a change.\n\n"
        "Regards,\n"
        "Clahan Technologies"
    )
    return {"subject": subject, "body": body}


def _interview_calendar_invite(
    *,
    attendee_name: str,
    attendee_email: str,
    technology: str,
    interview_date: str,
    interview_link: str,
) -> Optional[Dict[str, str]]:
    """Create the invite data locally; no email template endpoint is involved."""
    raw_start = _clean(interview_date)
    if not raw_start:
        return None
    try:
        start = datetime.fromisoformat(raw_start.replace("Z", "+00:00"))
        if start.tzinfo is not None:
            start = start.astimezone(LOCAL_TZ).replace(tzinfo=None)
        end = start + timedelta(hours=1)
    except ValueError:
        # The confirmation email still contains the client-selected slot;
        # only an .ics attachment requires an ISO-compatible date/time.
        return None
    return {
        "summary": f"Interview Discussion - {technology}",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "timezone": "Asia/Kolkata",
        "location": "Google Meet",
        "description": f"Clahan Technologies interview discussion for {technology}.\n\nMeeting link: {_clean(interview_link)}",
        "organizer_name": "Clahan Technologies",
        "organizer_email": _clean(getattr(settings, "FROM_EMAIL", None) or "sujithaofficial585@gmail.com"),
        "attendee_name": attendee_name,
        "attendee_email": attendee_email,
        "meeting_url": _clean(interview_link),
    }


def _requested_client_attachments(requirement: Dict[str, Any]) -> tuple[bool, bool, bool]:
    """Return whether the client requested a profile, TOC, and/or lab-cost workbook."""
    requested = [
        _clean(item).lower()
        for item in (
            requirement.get("requested_details")
            or (requirement.get("extracted") or {}).get("requested_details")
            or []
        )
        if _clean(item)
    ]
    request_text = "\n".join([*requested, _client_requirement_text(requirement).lower()])
    wants_profile = any(term in request_text for term in ("trainer profile", "client profile", "profile/cv", "profile / cv", "resume", "curriculum vitae", "cv"))
    wants_toc = any(term in request_text for term in ("toc", "table of content", "table of contents", "course agenda", "curriculum"))
    explicit_lab_cost_request = any(
        term in request_text for term in (
            "lab cost", "lab-cost", "lab charges", "lab estimate", "lab quotation",
            "lab quote", "lab pricing", "lab workbook", "workbook for lab",
            "cost for lab", "price for lab", "lab price",
        )
    )
    # Tools, setup, access, or a local/cloud lab are delivery notes. They do
    # not require the lab-cost workbook and must not stop the handoff when
    # that workbook cannot be built.
    broader_lab_mention = bool(re.search(
        r"\blab(?:oratory)?\s+(?:requirements?|required\s+tools?|setup|access|support|availability|preference|environment)\b"
        r"|\b(?:local|cloud)\s+lab(?:oratory)?\b"
        r"|\blab(?:oratory)?\b.{0,80}\b(?:required\s+tools?|local|cloud|access)\b",
        request_text,
        flags=re.IGNORECASE | re.DOTALL,
    )) or any(
        "lab" in _clean(item).lower() and any(
            word in _clean(item).lower() for word in ("availability", "setup", "tool")
        ) and "cost" not in _clean(item).lower()
        for item in (requirement.get("clahan_managed_details") or [])
    ) or any(
        _clean(item.get("category")) in {"lab_requirements", "lab_delivery_preference"}
        for item in (requirement.get("requirement_items") or [])
        if isinstance(item, dict)
    )
    if explicit_lab_cost_request:
        wants_lab_cost = True
    elif broader_lab_mention:
        # Keep the lab scope attached when the client calls out setup/access;
        # the separate explicit-request check controls whether its absence
        # blocks delivery.
        wants_lab_cost = True
    else:
        wants_lab_cost = bool(requirement.get("lab_cost_requested"))
    return wants_profile, wants_toc, wants_lab_cost


def _explicit_lab_workbook_required(requirement: Dict[str, Any]) -> bool:
    """Only an explicit lab-cost request can block the client handoff.

    Lab tools, setup, access, or a local/cloud lab are an inferred flag.
    Those still try to attach a workbook, but a failed workbook must not
    stop the profile, ToC, and slot handoff.
    """
    if requirement.get("explicit_lab_cost_requested") is True:
        return True
    requested = [
        _clean(item).lower()
        for item in (
            requirement.get("requested_details")
            or (requirement.get("extracted") or {}).get("requested_details")
            or []
        )
        if _clean(item)
    ]
    request_text = "\n".join([*requested, _client_requirement_text(requirement).lower()])
    explicit_phrase = bool(re.search(
        r"\blab(?:oratory)?\b.{0,50}\b(?:cost|price|charges?|quote|quotation|estimate)\b"
        r"|\b(?:cost|price|charges?|quote|quotation|estimate)\b.{0,50}\blab(?:oratory)?\b",
        request_text,
        flags=re.IGNORECASE | re.DOTALL,
    )) or bool(re.search(
        r"\blab(?:oratory)?\s+workbooks?\b|\bworkbooks?\s+for\s+(?:the\s+)?lab(?:oratory)?\b",
        request_text,
        flags=re.IGNORECASE,
    ))
    if explicit_phrase:
        return True
    inferred = (
        requirement.get("explicit_lab_cost_requested") is False
        or bool(requirement.get("lab_required_tools_requested"))
        or bool(_clean(requirement.get("lab_delivery_preference")))
        or bool(re.search(
            r"\blab(?:oratory)?\s+(?:requirements?|required\s+tools?|tools?|setup|access|support|availability|preference|environment)\b"
            r"|\b(?:local|cloud)\s+lab(?:oratory)?\b"
            r"|\blab(?:oratory)?\b.{0,80}\b(?:required\s+tools?|tools?|local|cloud|access|setup)\b",
            request_text,
            flags=re.IGNORECASE | re.DOTALL,
        ))
        or any(
            _clean(item.get("category")) in {"lab_requirements", "lab_delivery_preference"}
            for item in (requirement.get("requirement_items") or [])
            if isinstance(item, dict)
        )
    )
    if inferred:
        return False
    return bool(requirement.get("lab_cost_requested"))


def _has_client_supplied_toc(requirement: Dict[str, Any]) -> bool:
    for item in requirement.get("source_attachments") or []:
        if not isinstance(item, dict) or not item.get("safe_client_scope"):
            continue
        analysis = item.get("analysis") or {}
        filename = _clean(item.get("filename")).lower()
        if analysis.get("attachment_type") == "toc" or re.search(
            r"\b(?:toc|agenda|curriculum|syllabus|course[ _-]?outline)\b", filename,
        ):
            return True
    return False


def _client_supplied_toc_topics(requirement: Dict[str, Any]) -> List[str]:
    """Return client agenda topics supplied as a safe source attachment.

    Client-owned ToCs are authoritative: they are used for lab costing and
    must never be replaced by a generated trainer ToC in the client handoff.
    """
    topics: List[str] = []
    for item in requirement.get("source_attachments") or []:
        if not isinstance(item, dict) or not item.get("safe_client_scope"):
            continue
        filename = _clean(item.get("filename")).lower()
        analysis = item.get("analysis") or {}
        is_toc = analysis.get("attachment_type") == "toc" or bool(re.search(
            r"\b(?:toc|agenda|curriculum|syllabus|course[ _-]?outline)\b", filename,
        ))
        if not is_toc:
            continue
        candidates = analysis.get("topic_candidates") or analysis.get("toc_rows") or []
        if not candidates:
            candidates = str(analysis.get("extracted_text") or "").splitlines()
        for topic in candidates:
            value = _clean(topic.get("text") if isinstance(topic, dict) else topic)
            if value and value.lower() not in {existing.lower() for existing in topics}:
                topics.append(value)
    return topics[:180]


def _client_training_summary(requirement: Dict[str, Any]) -> str:
    rows: List[str] = []
    for label, keys in (
        ("Technology", ("technology_needed", "technology", "domain")),
        ("Training dates", ("training_dates", "date_range", "training_date", "dates")),
        ("Duration", ("duration", "duration_days", "number_of_days")),
        ("Timings", ("timing", "timings", "training_timing", "time")),
    ):
        value = ""
        for key in keys:
            value = _clean(requirement.get(key))
            if value:
                break
        if value:
            rows.append(f"- {label}: {value}")
    return "\n".join(rows)


def _trainer_scope_attachments(requirement: Dict[str, Any]) -> List[Dict[str, str]]:
    """Forward only bounded, explicitly captured client scope documents to trainers."""
    allowed_extensions = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt")
    subtype_by_extension = {
        ".pdf": "pdf", ".doc": "msword", ".docx": "vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xls": "vnd.ms-excel", ".xlsx": "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".csv": "csv", ".txt": "plain",
    }
    forwarded: List[Dict[str, str]] = []
    total_bytes = 0
    for item in requirement.get("source_attachments") or []:
        if not isinstance(item, dict) or not item.get("safe_client_scope"):
            continue
        filename = re.sub(r"[\r\n\\/]+", "_", _clean(item.get("filename")))[:160]
        content_base64 = _clean(item.get("content_base64"))
        extension = next((ext for ext in allowed_extensions if filename.lower().endswith(ext)), "")
        size_bytes = int(item.get("size_bytes") or 0)
        if not filename or not content_base64 or not extension or size_bytes <= 0 or size_bytes > 4 * 1024 * 1024:
            continue
        if total_bytes + size_bytes > 6 * 1024 * 1024:
            break
        forwarded.append({
            "filename": filename,
            "content_base64": content_base64,
            "subtype": subtype_by_extension[extension],
        })
        total_bytes += size_bytes
    return forwarded


def _client_toc_scope_attachments(requirement: Dict[str, Any]) -> List[Dict[str, str]]:
    """Return only the client-owned ToC attachment for the client handoff."""
    allowed_extensions = (".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".txt")
    subtype_by_extension = {
        ".pdf": "pdf", ".doc": "msword", ".docx": "vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xls": "vnd.ms-excel", ".xlsx": "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".csv": "csv", ".txt": "plain",
    }
    attachments: List[Tuple[int, Dict[str, str]]] = []
    for item in requirement.get("source_attachments") or []:
        if not isinstance(item, dict) or not item.get("safe_client_scope"):
            continue
        analysis = item.get("analysis") or {}
        filename = re.sub(r"[\r\n\\/]+", "_", _clean(item.get("filename")))[:160]
        is_toc = analysis.get("attachment_type") == "toc" or bool(re.search(
            r"\b(?:toc|agenda|curriculum|syllabus|course[ _-]?outline)\b", filename.lower(),
        ))
        extension = next((ext for ext in allowed_extensions if filename.lower().endswith(ext)), "")
        content_base64 = _clean(item.get("content_base64"))
        size_bytes = int(item.get("size_bytes") or 0)
        if not is_toc or not filename or not content_base64 or not extension or size_bytes <= 0 or size_bytes > 4 * 1024 * 1024:
            continue
        # When a client supplies the same ToC as both a PDF and an Excel
        # workbook, send the editable Excel copy at handoff and avoid a
        # duplicate PDF. Keep a source PDF as a fallback when no workbook
        # was supplied.
        priority = 0 if extension in {".xlsx", ".xls"} else 1
        attachments.append((priority, {
            "filename": filename,
            "content_base64": content_base64,
            "subtype": subtype_by_extension[extension],
        }))
    if not attachments:
        return []
    return [min(attachments, key=lambda item: item[0])[1]]


def _requested_toc_output_format(requirement: Dict[str, Any]) -> str:
    """Match an explicit client format; otherwise send the editable Excel TOC."""
    attachment_names = list(
        requirement.get("attachment_names")
        or (requirement.get("extracted") or {}).get("attachment_names")
        or []
    )
    source_attachments = requirement.get("source_attachments") or (requirement.get("extracted") or {}).get("source_attachments") or []
    for item in source_attachments:
        if isinstance(item, dict) and item.get("filename"):
            attachment_names.append(item.get("filename"))
    request_text = "\n".join([
        _client_requirement_text(requirement),
        *[_clean(item) for item in (requirement.get("requested_details") or [])],
        *[_clean(item) for item in attachment_names],
    ]).lower()
    if re.search(r"\b(?:xlsx|xls|excel|spreadsheet)\b", request_text) or any(
        _clean(name).lower().endswith((".xlsx", ".xls")) for name in attachment_names
    ):
        return "xlsx"
    if re.search(r"\b(?:pdf|docx|doc|word document)\b", request_text) or any(
        _clean(name).lower().endswith((".pdf", ".docx", ".doc")) for name in attachment_names
    ):
        return "pdf"
    return "xlsx"


def _requested_trainer_details_for_client(
    requirement: Dict[str, Any],
    trainer: Dict[str, Any],
    *,
    profile_attached: bool = False,
    toc_attached: bool = False,
    client_toc_supplied: bool = False,
) -> str:
    requested = {
        _clean(item).lower()
        for item in (
            requirement.get("requested_details")
            or (requirement.get("extracted") or {}).get("requested_details")
            or []
        )
        if _clean(item)
    }
    if not requested:
        requested = {"trainer profile", "cv", "resume", "linkedin profile", "availability", "commercials"}

    def wanted(*needles: str) -> bool:
        return any(any(needle in item for needle in needles) for item in requested)

    def first_value(*keys: str) -> str:
        for key in keys:
            value = trainer.get(key)
            if isinstance(value, list):
                text = ", ".join(_clean(item) for item in value if _clean(item))
            else:
                text = _clean(value)
            if text:
                return text
        return ""

    def clean_reply_text(value: str) -> str:
        text = _clean(value)
        text = re.split(r"(?im)^\s*on .+ wrote:\s*$", text)[0]
        text = re.split(r"(?im)^\s*from:\s*", text)[0]
        lines = []
        for line in text.splitlines():
            stripped = _clean(line)
            if not stripped or stripped.startswith(">"):
                continue
            if re.search(r"(?i)\b(dear|regards),?\s*(clahan|team|trainer|megha|mohit)?\b", stripped):
                continue
            lines.append(stripped)
        return "\n".join(lines).strip()

    reply_detail_text = clean_reply_text(first_value("details_reply_text", "trainer_details_text", "mail1_reply_text", "mail2_reply_text", "reply_text", "last_reply_snippet"))

    def extract_links(text: str) -> List[str]:
        links = re.findall(r"https?://[^\s<>)]+", text or "", flags=re.IGNORECASE)
        cleaned: List[str] = []
        for link in links:
            clean_link = link.rstrip(".,;:")
            if clean_link not in cleaned:
                cleaned.append(clean_link)
        return cleaned

    def linkedin_link(text: str) -> str:
        return linkedin_profile_url(text)

    def reply_lines(*needles: str, limit: int = 3) -> str:
        matches: List[str] = []
        for line in reply_detail_text.splitlines():
            text = _clean(line)
            if not text:
                continue
            lower = text.lower()
            if any(needle in lower for needle in needles):
                matches.append(text)
            if len(matches) >= limit:
                break
        return "; ".join(matches)

    lines: List[str] = []
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name"))
    if trainer_name:
        lines.append(f"- Trainer: {trainer_name}")
    if wanted("trainer profile", "profile"):
        resume = first_value("resume_url", "resume_link", "cv_url", "cv_link", "resume_filename", "source_file")
        if profile_attached:
            lines.append("- Trainer profile/CV: attached for review")
        elif resume:
            lines.append(f"- Trainer profile/CV: {resume}")
    if wanted("cv", "resume"):
        resume = first_value("resume_url", "resume_link", "cv_url", "cv_link", "resume_filename", "source_file")
        if profile_attached:
            resume_line = "- CV/resume: attached for review"
            if resume_line not in lines:
                lines.append(resume_line)
        elif resume:
            resume_line = f"- CV/resume: {resume}"
            if resume_line not in lines:
                lines.append(resume_line)
    if wanted("linkedin", "linked in"):
        linkedin = next((link for key in ("linkedin", "linkedin_url", "linkedin_profile")
                         if (link := linkedin_profile_url(trainer.get(key)))), "") or linkedin_link(reply_detail_text)
        if linkedin:
            lines.append(f"- LinkedIn profile: {linkedin}")
    if wanted("availability", "available", "slot"):
        availability = first_value("availability", "available_dates", "availability_text")
        if availability:
            lines.append(f"- Availability: {clean_reply_text(availability)[:300]}")
    if wanted("commercial", "rate"):
        amounts = _trainer_commercial_amounts(trainer.get("commercials") or trainer.get("commercial_text") or trainer.get("commercial_details") or reply_detail_text)
        if amounts:
            lines.append("- Commercials: " + ", ".join(f"INR {amount:,.0f} per day/session" for amount in amounts))
        else:
            commercial_text = first_value("commercials", "commercial_text", "commercial_details") or reply_lines("commercial", "rate", "charges", "fee", "inr", "rs", "₹")
            if commercial_text:
                lines.append(f"- Commercials: {commercial_text[:400]}")
    if toc_attached:
        lines.append("- ToC/course agenda: attached for review")
    elif wanted("toc", "agenda", "curriculum") and not client_toc_supplied:
        toc = first_value("toc_reply_text", "toc_text", "toc", "course_agenda", "agenda")
        if toc:
            lines.append(f"- ToC/course agenda: {toc[:800]}")
    if wanted("certification"):
        certifications = first_value("certifications", "certification")
        if certifications:
            lines.append(f"- Certifications: {certifications}")
    if wanted("lab"):
        lab = first_value("lab_support", "lab_details", "lab_cost")
        if lab:
            lines.append(f"- Lab support: {lab}")
    return "\n".join(lines)


async def _post_with_local_fallback(
    client: httpx.AsyncClient,
    url: str,
    **kwargs: Any,
) -> httpx.Response:
    try:
        return await client.post(url, **kwargs)
    except httpx.RequestError:
        for service_base, local_base in LOCAL_SERVICE_FALLBACKS.items():
            if url.startswith(service_base):
                fallback_url = local_base + url[len(service_base):]
                return await client.post(fallback_url, **kwargs)
        raise


async def _get_with_local_fallback(
    client: httpx.AsyncClient,
    url: str,
    **kwargs: Any,
) -> httpx.Response:
    try:
        return await client.get(url, **kwargs)
    except httpx.RequestError:
        for service_base, local_base in LOCAL_SERVICE_FALLBACKS.items():
            if url.startswith(service_base):
                fallback_url = local_base + url[len(service_base):]
                return await client.get(fallback_url, **kwargs)
        raise


async def _load_requirement_from_owner(requirement_id: str, db: AsyncIOMotorDatabase) -> Optional[Dict[str, Any]]:
    try:
        requirement = await get_requirement(requirement_id)
        return requirement if requirement.get("requirement_id") else None
    except Exception:
        logger.exception("Failed to load requirement %s from client-requirements-service", requirement_id)
        return None


def _norm(value: Any) -> str:
    if isinstance(value, list):
        value = " ".join(_clean(item) for item in value)
    elif isinstance(value, dict):
        value = " ".join(f"{key} {val}" for key, val in value.items())
    return re.sub(r"[^a-z0-9+#.]+", " ", _clean(value).lower()).strip()


def _tokens(value: Any) -> set[str]:
    return {token for token in _norm(value).split() if len(token) > 1}


def _technology_tokens(value: Any) -> List[str]:
    stopwords = {"and", "with", "the", "for", "training", "trainer", "requirement"}
    tokens: List[str] = []
    for token in re.findall(r"[a-z0-9+#.]+", _clean(value).lower()):
        if len(token) > 1 and token not in stopwords and token not in tokens:
            tokens.append(token)
    return tokens


def _date_tokens(value: Any) -> set[str]:
    text = _clean(value).lower()
    tokens: set[str] = set()
    tokens.update(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", text))
    for match in re.finditer(r"\b\d{1,2}\s*[/-]\s*\d{1,2}(?:\s*[/-]\s*\d{2,4})?\b", text):
        tokens.add(re.sub(r"\s+", "", match.group(0)))
    for match in re.finditer(
        r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*(?:\s+\d{2,4})?\b",
        text,
    ):
        tokens.add(re.sub(r"\s+", " ", match.group(0)))
    return tokens


def _requirement_date_tokens(requirement: Dict[str, Any]) -> set[str]:
    tokens: set[str] = set()
    for key in ("training_dates", "preferred_dates", "timeline_start", "timeline_end", "dates"):
        tokens |= _date_tokens(requirement.get(key))
    return tokens


async def _trainer_has_date_conflict(db: AsyncIOMotorDatabase, trainer_id: str, requirement: Dict[str, Any]) -> bool:
    if not trainer_id:
        return False
    cursor = db["shortlists"].find(
        {"top_trainers.trainer_id": trainer_id},
        {"_id": 0, "requirement_id": 1, "training_dates": 1, "timeline_start": 1, "timeline_end": 1, "top_trainers": 1},
    )
    shortlists = await cursor.limit(5000).to_list(length=5000)
    linked_ids = [
        _clean(shortlist.get("requirement_id")) for shortlist in shortlists
        if _clean(shortlist.get("requirement_id")) != _clean(requirement.get("requirement_id"))
    ]
    linked_requirements = await get_requirements_by_ids(linked_ids)
    selected_requirements = await get_selected_requirement_rows(
        _clean(requirement.get("requirement_id")), trainer_id,
    )
    if await shared_trainer_has_date_conflict(
        db,
        trainer_id,
        requirement,
        linked_requirements=linked_requirements,
        selected_requirements=selected_requirements,
    ):
        return True
    required_tokens = _requirement_date_tokens(requirement)
    if not required_tokens:
        return False
    active_stages = {"selected", "toc_requested", "toc_received_pending", "training_confirmed", "po_requested", "client_po_received", "invoice_generated", "invoice_draft_sent_for_review", "invoice_sent"}
    for shortlist in shortlists:
        if shortlist.get("requirement_id") == requirement.get("requirement_id"):
            continue
        linked_req = linked_requirements.get(_clean(shortlist.get("requirement_id"))) or {}
        linked_selection = linked_req.get("selected_trainer_id")
        if linked_selection == "" or (linked_selection is not None and str(linked_selection) != str(trainer_id)):
            continue
        for trainer in shortlist.get("top_trainers") or []:
            if _clean(trainer.get("trainer_id")) != _clean(trainer_id):
                continue
            stage = _clean(trainer.get("pipeline_status") or trainer.get("status")).lower()
            if stage not in active_stages:
                continue
            conflict_text = " ".join(_clean(v) for v in [
                trainer.get("interview_date"),
                trainer.get("training_dates"),
                trainer.get("slot_reply_text"),
                shortlist.get("training_dates"),
                shortlist.get("timeline_start"),
                shortlist.get("timeline_end"),
            ])
            if required_tokens & (_date_tokens(conflict_text) | _requirement_date_tokens(linked_req)):
                return True
    return False


async def _already_selected_trainer_ids(
    db: AsyncIOMotorDatabase,
    requirement: Dict[str, Any],
) -> set[str]:
    """Find trainers already selected for another requirement."""
    # With explicit dates, the date-conflict filter below decides availability.
    # Keep the older global hold only while this requirement has no usable dates.
    if training_date_keys(requirement):
        return set()
    requirement_id = _clean(requirement.get("requirement_id"))
    selected_stages = {
        "selected",
        "toc_requested",
        "toc_received_pending",
        "training_confirmed",
        "po_requested",
        "client_po_received",
        "invoice_generated",
        "invoice_draft_sent_for_review",
        "invoice_sent",
    }

    selected_ids: set[str] = set()
    requirements = await get_selected_requirement_rows(requirement_id)
    for item in requirements:
        if _clean(item.get("status")).lower() in TERMINAL_REQUIREMENT_STATES:
            continue
        selected_id = _clean(item.get("selected_trainer_id"))
        if selected_id:
            selected_ids.add(selected_id)

    shortlists = db["shortlists"].find(
        {
            "requirement_id": {"$ne": requirement_id},
            "$or": [
                {"top_trainers.selected": True},
                {"top_trainers.selection_status": "selected"},
                {"top_trainers.pipeline_status": {"$in": list(selected_stages)}},
                {"top_trainers.status": {"$in": list(selected_stages)}},
            ],
        },
        {"_id": 0, "requirement_id": 1, "top_trainers": 1},
    )
    async for shortlist in shortlists:
        linked_requirement = await _load_requirement_from_owner(
            _clean(shortlist.get("requirement_id")), db
        ) or {}
        if _clean(linked_requirement.get("status")).lower() in TERMINAL_REQUIREMENT_STATES:
            continue
        linked_selection = linked_requirement.get("selected_trainer_id")
        if linked_selection == "":
            continue
        for trainer in shortlist.get("top_trainers") or []:
            stage = _clean(trainer.get("pipeline_status") or trainer.get("status")).lower()
            if (
                trainer.get("selected") is True
                or _clean(trainer.get("selection_status")).lower() == "selected"
                or stage in selected_stages
            ):
                trainer_id = _clean(trainer.get("trainer_id"))
                if trainer_id and (linked_selection in (None, "") or str(linked_selection) == trainer_id):
                    selected_ids.add(trainer_id)
    return selected_ids


def _profile_text(trainer: Dict[str, Any]) -> str:
    parts = [
        trainer.get("name"),
        trainer.get("trainer_name"),
        trainer.get("title"),
        trainer.get("role_designation"),
        trainer.get("technologies"),
        trainer.get("skills"),
        trainer.get("certifications"),
        trainer.get("primary_category"),
        trainer.get("technology_category"),
        trainer.get("category"),
        trainer.get("domain"),
        trainer.get("secondary_categories"),
        trainer.get("specialisation_tags"),
        trainer.get("specialty_tags"),
        trainer.get("industry_focus"),
        trainer.get("summary"),
        trainer.get("past_clients"),
        trainer.get("resume_text"),
        trainer.get("combined_text", "")[:8000] if isinstance(trainer.get("combined_text"), str) else "",
        trainer.get("resume", "")[:5000] if isinstance(trainer.get("resume"), str) else "",
    ]
    return _norm(parts)


def _profile_evidence_text(trainer: Dict[str, Any]) -> str:
    return _norm([
        _profile_text(trainer),
        trainer.get("details_reply_text"),
        trainer.get("trainer_details_text"),
        trainer.get("mail1_reply_text"),
        trainer.get("mail2_reply_text"),
        trainer.get("reply_text"),
        trainer.get("last_reply_snippet"),
    ])


def _client_profile_evidence_items(trainer: Dict[str, Any], technology: str) -> List[str]:
    evidence_text = _profile_evidence_text(trainer)
    items: List[str] = []
    missing: List[str] = []
    technology_tokens = _technology_tokens(technology)
    matched_tokens = [token for token in technology_tokens if token in evidence_text]
    if technology_tokens and len(matched_tokens) == len(technology_tokens):
        items.append(f"Confirmed technology alignment: {_clean(technology)}")
    elif matched_tokens:
        items.append(f"Partial technology evidence found: {', '.join(matched_tokens)}")
        missing.append(f"Additional {_clean(technology)} evidence should be confirmed with trainer")
    elif technology:
        missing.append(f"{_clean(technology)} evidence not found in available trainer data")

    if re.search(r"\b(?:training|trained|trainer|workshop|bootcamp|session|facilitat|delivered)\w*\b", evidence_text):
        items.append("Training delivery experience: confirmed from trainer profile or reply")
    else:
        missing.append("Training delivery experience proof not found")

    if re.search(r"\b(?:implementation|implemented|deploy(?:ed|ment)?|project|migration|pipeline|production|devops|automation|iac|infrastructure)\w*\b", evidence_text):
        items.append("Implementation/project exposure: confirmed from trainer profile or reply")
    else:
        missing.append("Implementation/project proof not found")

    approved_bullets = [
        _clean(value) for value in _as_list(trainer.get("approved_profile_bullets")) if _clean(value)
    ] if trainer.get("profile_enhancement_status") == "approved" else []
    if approved_bullets:
        items.extend(f"Approved client-fit point: {value}" for value in approved_bullets[:4])

    items.extend(f"Needs confirmation: {value}" for value in missing[:3])
    return items


def _client_profile_ready_for_handoff(trainer: Dict[str, Any], technology: str) -> bool:
    """Client TOC/profile handoff is allowed only with requirement-aligned trainer evidence."""
    evidence_items = _client_profile_evidence_items(trainer, technology)
    return bool(evidence_items) and not any(str(item).startswith("Needs confirmation:") for item in evidence_items)


def _resume_confirms_domain_experience(trainer: Dict[str, Any], domain: str) -> bool:
    resume_text = _norm([
        trainer.get("combined_text", "")[:8000] if isinstance(trainer.get("combined_text"), str) else "",
        trainer.get("resume", "")[:5000] if isinstance(trainer.get("resume"), str) else "",
        trainer.get("summary"),
        trainer.get("experience_raw"),
    ])
    domain_terms = [term.lower() for term in re.findall(r"[a-z0-9+#.]+", _clean(domain)) if len(term) > 1]
    has_domain = bool(domain_terms) and all(term in resume_text for term in domain_terms)
    has_experience = bool(re.search(r"\b(?:experience|implementation|implemented|training|trained|delivered|facilitat)\w*\b", resume_text))
    return has_domain and has_experience


def _category_text(trainer: Dict[str, Any]) -> str:
    return _norm([
        trainer.get("primary_category"),
        trainer.get("technology_category"),
        trainer.get("category"),
        trainer.get("domain"),
        trainer.get("secondary_categories"),
        trainer.get("specialisation_tags"),
        trainer.get("specialty_tags"),
        trainer.get("technologies"),
        trainer.get("skills"),
    ])


def _trainer_experience(trainer: Dict[str, Any]) -> float:
    from shared.trainer_experience import profile_experience_years
    return profile_experience_years(trainer) or 0.0


def _has_resume(trainer: Dict[str, Any]) -> bool:
    return bool(
        trainer.get("resume")
        or trainer.get("resume_url")
        or trainer.get("upload_id")
        or trainer.get("source_sheet") == "resume_upload"
    )


def _term_matches(terms: List[str], text: str) -> List[str]:
    matches: List[str] = []
    for term in terms:
        norm = _norm(term)
        if norm and f" {norm} " in f" {text} ":
            matches.append(term)
    return matches


def _quality(score: float) -> str:
    if score >= 80:
        return "excellent"
    if score >= 60:
        return "strong"
    if score >= 40:
        return "good"
    return "exploratory"


def _trainer_location(trainer: Dict[str, Any]) -> str:
    """Read the location consistently from profiles imported by any source."""
    return _clean(
        trainer.get("location")
        or trainer.get("current_location")
        or trainer.get("city")
        or trainer.get("base_location")
    )


def _is_same_location(trainer: Dict[str, Any], preferred_location: str) -> bool:
    preferred = _norm(preferred_location)
    current = _norm(_trainer_location(trainer))
    return bool(preferred and current and (preferred in current or current in preferred))


def _location_balanced_trainers(
    scored: List[Dict[str, Any]], preferred_location: str, limit: int = 10,
) -> List[Dict[str, Any]]:
    """Prefer five local and five other-location qualified trainers.

    The input remains score-sorted.  If either group contains fewer than five,
    its unused places are filled by the best remaining qualified trainers so a
    client can still receive up to ten choices.
    """
    if not _clean(preferred_location):
        return scored[:limit]
    local = [trainer for trainer in scored if _is_same_location(trainer, preferred_location)]
    other = [trainer for trainer in scored if not _is_same_location(trainer, preferred_location)]
    chosen = local[:5] + other[:5]
    chosen_ids = {_clean(trainer.get("trainer_id")) for trainer in chosen}
    for trainer in scored:
        if len(chosen) >= limit:
            break
        if _clean(trainer.get("trainer_id")) not in chosen_ids:
            chosen.append(trainer)
            chosen_ids.add(_clean(trainer.get("trainer_id")))
    return chosen


def _score_trainer(trainer: Dict[str, Any], requirement: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    # Profile extraction and activation are automated; matching does not wait on review.
    profile_review_required = False
    if requirement.get("must_have_linkedin") and not trainer.get("linkedin"):
        return None
    if requirement.get("must_have_resume") and not _has_resume(trainer):
        return None

    technology = _clean(
        requirement.get("technology_needed")
        or requirement.get("domain")
        or requirement.get("title")
        or requirement.get("job_title")
    )
    required_skills = list(dict.fromkeys(
        _as_list(requirement.get("required_skills"))
        + _as_list(requirement.get("skills"))
        + _as_list(requirement.get("requested_topics"))
        + _as_list(requirement.get("topics"))
        + _as_list(requirement.get("custom_topics"))
    ))
    preferred_skills = _as_list(requirement.get("preferred_skills"))
    required_certifications = _as_list(requirement.get("required_certifications"))
    required_terms = [term for term in [technology, *required_skills] if term]

    profile = _profile_text(trainer)
    matched_certifications: List[str] = []
    if required_certifications:
        certification_evidence = _norm([
            trainer.get("certifications"),
            trainer.get("certification"),
            trainer.get("certificates"),
            trainer.get("licenses"),
            trainer.get("summary"),
            trainer.get("combined_text", "")[:8000] if isinstance(trainer.get("combined_text"), str) else "",
            trainer.get("resume", "")[:5000] if isinstance(trainer.get("resume"), str) else "",
        ])
        matched_certifications = _term_matches(required_certifications, certification_evidence)
    category = _category_text(trainer)
    score = 0.0
    breakdown: Dict[str, Any] = {}

    technology_tokens = _tokens(technology)
    all_tokens = set(category.split()) | set(profile.split())
    if technology:
        norm_technology = _norm(technology)
        if f" {norm_technology} " in f" {category} ":
            tech_score = 35.0
        elif f" {norm_technology} " in f" {profile} ":
            tech_score = 28.0
        else:
            tech_score = 18.0 * (len(technology_tokens & all_tokens) / max(len(technology_tokens), 1))
        score += tech_score
        breakdown["technology"] = round(tech_score, 2)

    from shared.toc_quality import topic_is_covered
    required_matches = [skill for skill in required_skills if topic_is_covered(skill, profile)]
    preferred_matches = _term_matches(preferred_skills, profile)
    skill_score = 25.0 * (len(required_matches) / max(len(required_skills), 1)) if required_skills else 0.0
    skill_score += min(8.0, 2.0 * len(preferred_matches))
    score += skill_score
    breakdown["skills"] = round(skill_score, 2)
    breakdown["matched_required_skills"] = required_matches
    breakdown["matched_preferred_skills"] = preferred_matches
    breakdown["matched_required_certifications"] = matched_certifications

    min_exp = _safe_float(requirement.get("min_experience_years"), 0.0)
    exp = _trainer_experience(trainer)
    if min_exp > 0 and exp < min_exp:
        return None
    # Domain and explicit required topics are eligibility criteria, not just
    # ranking signals. Never fill a five-person shortlist with underqualified
    # profiles when fewer than five candidates meet the stated scope.
    if technology and not topic_is_covered(technology, profile):
        return None
    if len(required_matches) != len(required_skills):
        return None
    if len(matched_certifications) != len(required_certifications):
        return None
    exp_score = 15.0 if min_exp and exp >= min_exp else min(exp * 1.5, 15.0)
    score += exp_score
    breakdown["experience"] = round(exp_score, 2)

    preferred_location = _clean(requirement.get("preferred_location") or requirement.get("location"))
    trainer_location = _trainer_location(trainer)
    location_score = 10.0 if _is_same_location(trainer, preferred_location) else 0.0
    score += location_score
    breakdown["location"] = round(location_score, 2)

    credibility_score = 0.0
    if trainer.get("linkedin"):
        credibility_score += 2.0
    if _has_resume(trainer):
        credibility_score += 3.0
    if _as_list(trainer.get("certifications")):
        credibility_score += 2.0
    if trainer.get("training_count") or trainer.get("past_clients"):
        credibility_score += 2.0
    credibility_score += min(_safe_float(trainer.get("resume_rank_score"), 0.0) * 0.1, 3.0)
    score += credibility_score
    breakdown["credibility"] = round(credibility_score, 2)

    public = {k: v for k, v in trainer.items() if k not in {"_id", "combined_text"}}
    public["trainer_id"] = _clean(public.get("trainer_id")) or f"TR-{uuid.uuid4().hex[:8].upper()}"
    public["name"] = _clean(public.get("name") or public.get("trainer_name") or "Trainer")
    public["email"] = _clean(public.get("email") or public.get("trainer_email"))
    public["title"] = _clean(public.get("role_designation") or public.get("title"))
    public["technologies"] = _clean(public.get("technologies") or public.get("technology_category") or public.get("domain"))
    public["experience_years"] = exp
    public["match_score"] = round(min(score, 100.0), 2)
    public["score_breakdown"] = breakdown
    public["match_quality"] = _quality(public["match_score"])
    public["recommended_next_action"] = "Contact trainer and confirm availability"
    public["profile_review_required"] = profile_review_required
    if profile_review_required:
        public["recommended_next_action"] = "Review the uploaded profile before contacting this trainer"
    return public


def _merge_pipeline_state(new_trainer: Dict[str, Any], old_trainer: Dict[str, Any]) -> Dict[str, Any]:
    preserve_keys = {
        "pipeline_status",
        "status",
        "last_mail_type",
        "last_mailed_at",
        "email_stage",
        "reply_received",
        "reply_text",
        "reply_sentiment",
        "slots",
        "selected",
        "client_slot_sent",
        "client_slot_sent_at",
        "client_slots_sent",
        "client_slots_sent_at",
        "client_slots_email_id",
        "client_slot_error",
        "client_handoff_error_detail",
        "client_handoff_retry_after",
        "client_handoff_input_version",
        "client_handoff_package_id",
        "slot_status",
        "slot_reply_text",
        "pending_slot_reply_text",
        "slot_count",
        "slots_received",
        "slot_intent",
        "missing_requested_details",
        "document_review",
        "requirement_fit",
        "requirement_fit_score",
        "requirement_fit_status",
        "commercial_status",
        "toc_status",
        "interview_date",
        "interview_link",
    }
    merged = dict(new_trainer)
    for key, value in old_trainer.items():
        if key in preserve_keys or key.startswith("last_") or key.endswith("_at"):
            merged[key] = value
    return merged


def _is_active_pipeline_trainer(trainer: Dict[str, Any]) -> bool:
    stage = _clean(trainer.get("pipeline_status") or trainer.get("status")).lower()
    return stage in ACTIVE_PIPELINE_STAGES


def _all_mail_batch_rules(requirement: Dict[str, Any]) -> str:
    """Non-negotiable batch policy supplied to every AI-written workflow email."""
    shared = (
        "Use only verified requirement, trainer, client, ToC, lab and commercial facts. Name every requested "
        "technology rather than replacing it with a vague label. Never invent a profile, LinkedIn URL, price, date, "
        "availability, attachment, approval, selection, booked interview, PO, invoice or completion status. Do not "
        "disclose internal margins. Clahan prepares ToC, lab-cost estimates and commercials from the client scope and "
        "verified pricing; never ask a trainer to quote those items."
    )
    if _is_proposal_requirement(requirement):
        return (
            "Batch type: PROPOSAL. This is prospective, not confirmed training. Keep unknown dates, budget and delivery "
            "arrangements tentative, ask about interest and feasibility, and call generated material proposed. Do not claim "
            "client approval or selection. " + shared
        )
    return (
        "Batch type: CONFIRMED REQUIREMENT. Use the agreed scope and supplied schedule, move toward allocation and delivery "
        "feasibility, but do not imply the trainer is selected or an interview, PO, invoice or training is confirmed. " + shared
    )


def _subject_body_from_model(text: str, fallback_subject: str) -> Dict[str, str]:
    subject_match = re.search(r"SUBJECT:\s*(.+)", text, flags=re.IGNORECASE)
    body_match = re.search(r"BODY:\s*([\s\S]+)", text, flags=re.IGNORECASE)
    body = _clean(body_match.group(1) if body_match else text)
    if not body:
        raise ValueError("AI returned an empty email")
    subject = _clean(subject_match.group(1) if subject_match else fallback_subject) or fallback_subject
    return {"subject": subject, "body": body}


def _gemini_failure_context(exc: Exception) -> Dict[str, Any]:
    """Extract a safe provider explanation and a cooldown for automatic retries."""
    details = getattr(exc, "details", None)
    if not isinstance(details, dict):
        details = {}
    error = details.get("error") if isinstance(details.get("error"), dict) else details
    provider_message = _clean(getattr(exc, "message", "") or error.get("message", ""))
    provider_message = re.sub(r"(?i)(api[_-]?key|token)=\S+", r"\1=[redacted]", provider_message)
    provider_message = re.sub(r"\s+", " ", provider_message).strip()[:280]

    retry_seconds = None
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    retry_after = headers.get("Retry-After") if headers and hasattr(headers, "get") else None
    if retry_after:
        try:
            retry_seconds = max(0, int(float(retry_after)))
        except (TypeError, ValueError):
            retry_seconds = None

    error_details = error.get("details", []) if isinstance(error, dict) else []
    if isinstance(error_details, list):
        for item in error_details:
            if not isinstance(item, dict):
                continue
            item_type = str(item.get("@type", "")).lower()
            if "retryinfo" in item_type:
                delay = str(item.get("retryDelay", ""))
                match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(s|m|h)\s*", delay, re.IGNORECASE)
                if match:
                    multiplier = {"s": 1, "m": 60, "h": 3600}[match.group(2).lower()]
                    retry_seconds = max(retry_seconds or 0, int(float(match.group(1)) * multiplier))

    message_delay = re.search(
        r"retry\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h)\b",
        provider_message,
        re.IGNORECASE,
    )
    if message_delay:
        unit = message_delay.group(2).lower()
        multiplier = 3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1
        retry_seconds = max(retry_seconds or 0, int(float(message_delay.group(1)) * multiplier))

    quota_ids = []
    if isinstance(error_details, list):
        for item in error_details:
            if isinstance(item, dict) and "quotafailure" in str(item.get("@type", "")).lower():
                for violation in item.get("violations", []) or []:
                    if isinstance(violation, dict):
                        quota_ids.append(str(violation.get("quotaId", "")).lower())
    if not retry_seconds and any("perday" in quota_id or "per_day" in quota_id for quota_id in quota_ids):
        try:
            now_pacific = datetime.now(timezone.utc).astimezone(ZoneInfo("America/Los_Angeles"))
            next_midnight = datetime.combine(now_pacific.date() + timedelta(days=1), datetime.min.time(), tzinfo=now_pacific.tzinfo)
            retry_seconds = max(1, int((next_midnight - now_pacific).total_seconds()))
        except ZoneInfoNotFoundError:
            retry_seconds = 24 * 60 * 60

    status = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    try:
        status = int(status)
    except (TypeError, ValueError):
        status = None
    if status == 429 and not retry_seconds:
        # Avoid hammering an exhausted project when Google omits RetryInfo.
        retry_seconds = 15 * 60

    retry_seconds = min(retry_seconds, 48 * 60 * 60) if retry_seconds else None
    return {"status": status, "message": provider_message, "retry_seconds": retry_seconds}


def _format_retry_delay(seconds: int) -> str:
    if seconds >= 3600:
        hours = (seconds + 3599) // 3600
        return f"about {hours} hour{'s' if hours != 1 else ''}"
    if seconds >= 60:
        minutes = (seconds + 59) // 60
        return f"about {minutes} minute{'s' if minutes != 1 else ''}"
    return f"about {max(1, seconds)} second{'s' if seconds != 1 else ''}"


async def _invoke_mail_model(instructions: str, prompt: str) -> str:
    """Call the configured mail model. AI generation must already be enabled."""
    ai_provider = str(getattr(settings, "AI_PROVIDER", "openai") or "openai").strip().lower()
    if ai_provider == "gemini":
        api_key = _clean(getattr(settings, "GEMINI_API_KEY", ""))
        if not api_key:
            raise HTTPException(502, "Gemini email generation is not configured. Select Template mode or configure GEMINI_API_KEY.")
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        configured_model = (_clean(getattr(settings, "GEMINI_MODEL", "")) or "gemini-2.5-flash").removeprefix("models/")
        contents = f"{instructions}\n\n{prompt}"

        async def generate(model_name: str) -> str:
            # The Google Gen AI SDK already retries transient 429/5xx responses
            # with exponential backoff. Avoid wrapping it in a second retry loop.
            response = await client.aio.models.generate_content(
                model=model_name,
                contents=contents,
                config=types.GenerateContentConfig(temperature=0.35, max_output_tokens=650),
            )
            return _clean(getattr(response, "text", ""))

        def list_generation_models() -> List[str]:
            names = []
            for model in client.models.list():
                actions = getattr(model, "supported_actions", None) or []
                if "generateContent" not in actions:
                    continue
                name = _clean(getattr(model, "name", "")).removeprefix("models/")
                if name and name != configured_model:
                    names.append(name)
            return sorted(
                set(names),
                key=lambda name: (
                    0 if "flash-lite" in name.lower() else
                    1 if "flash" in name.lower() else
                    2,
                    "preview" in name.lower(),
                    name,
                ),
            )

        def error_status(exc: Exception) -> Optional[int]:
            try:
                return int(getattr(exc, "code", None) or getattr(exc, "status_code", None))
            except (TypeError, ValueError):
                return None

        try:
            output_text = await generate(configured_model)
            logger.info("Gemini trainer email generated with configured model %s", configured_model)
        except Exception as configured_error:
            is_not_found = error_status(configured_error) == 404 or "not found" in str(configured_error).lower()
            is_rate_limited = error_status(configured_error) == 429 or "429" in str(configured_error)
            if not (is_not_found or is_rate_limited):
                raise

            available_models = await asyncio.to_thread(list_generation_models)
            if not available_models:
                if is_rate_limited:
                    raise configured_error
                raise RuntimeError("Gemini found no models available for generateContent on this API key.") from configured_error

            last_not_found = configured_error
            # A 429 can be scoped to one model's quota. Try a lighter enabled
            # model once; avoid a long cascade of retries against every model.
            candidate_models = available_models[:1] if is_rate_limited else available_models
            for model_name in candidate_models:
                try:
                    output_text = await generate(model_name)
                    logger.info("Gemini trainer email generated with fallback model %s", model_name)
                    break
                except Exception as exc:
                    candidate_not_found = error_status(exc) == 404 or "not found" in str(exc).lower()
                    candidate_rate_limited = error_status(exc) == 429 or "429" in str(exc)
                    if not (candidate_not_found if is_not_found else candidate_rate_limited):
                        raise
                    last_not_found = exc
                    logger.warning("Gemini fallback model %s returned %s", model_name, error_status(exc) or "an error")
            else:
                raise configured_error if is_rate_limited else last_not_found
    elif ai_provider == "ollama":
        if not _clean(getattr(settings, "OLLAMA_URL", "")) or not _clean(getattr(settings, "OLLAMA_MODEL", "")):
            raise HTTPException(502, "Ollama email generation is not configured. Select Template mode or configure Ollama.")
        from app.ollama_client import OllamaClient
        response = await OllamaClient(settings.OLLAMA_URL).responses.create(
            model=settings.OLLAMA_MODEL,
            instructions=instructions,
            input=prompt,
            max_output_tokens=650,
        )
        output_text = getattr(response, "output_text", "")
    elif ai_provider == "openai":
        if not _clean(settings.OPENAI_API_KEY):
            raise HTTPException(502, "AI email generation is not configured. Select Template mode or configure AI.")
        from openai import AsyncOpenAI
        response = await AsyncOpenAI(api_key=settings.OPENAI_API_KEY).responses.create(
            model=settings.OPENAI_MODEL or "gpt-5.5",
            reasoning={"effort": "low"},
            text={"verbosity": "low"},
            instructions=instructions,
            input=prompt,
            max_output_tokens=650,
        )
        output_text = getattr(response, "output_text", "")
    elif ai_provider == "aimlapi":
        api_key = _clean(getattr(settings, "AIMLAPI_API_KEY", ""))
        model = _clean(getattr(settings, "AIMLAPI_MODEL", ""))
        if not api_key or not model:
            raise HTTPException(
                502,
                "AIMLAPI email generation is not configured. Set AIMLAPI_API_KEY and AIMLAPI_MODEL, or select Template mode.",
            )
        from openai import AsyncOpenAI

        client = AsyncOpenAI(
            api_key=api_key,
            base_url=_clean(getattr(settings, "AIMLAPI_BASE_URL", "")) or "https://api.aimlapi.com/v1",
            timeout=90,
            max_retries=1,
        )
        response = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": instructions},
                {"role": "user", "content": prompt},
            ],
            temperature=0.35,
            max_tokens=650,
        )
        output_text = response.choices[0].message.content or ""
    elif ai_provider not in {"gemini", "ollama"}:
        raise HTTPException(502, f"Unsupported trainer-service AI provider: {ai_provider}")
    text = _clean(output_text)
    if not text:
        raise ValueError("AI returned an empty email")
    return text


async def _ai_stage_mail(
    *,
    trainer_name: str,
    domain: str,
    mail_type: str,
    fallback_subject: str,
    fallback_body: str,
    batch_rules: str = "",
) -> Dict[str, str]:
    """Write a later-stage trainer email from the approved reference facts."""
    instructions = (
        "Write one concise professional trainer email for Clahan Technologies for the stated workflow stage. "
        "Use the reference only for verified facts and required actions. Do not copy it as a script and do not "
        "mention that a template exists. Do not invent dates, rates, links, attachments, approvals, selections, "
        "or completion status. Address the trainer by name and finish with exactly: Regards, Clahan Technologies. "
        "Return exactly: SUBJECT: <subject> followed by BODY: <body>."
    )
    prompt = (
        f"Stage: {mail_type}\nTrainer: {trainer_name}\nDomain: {domain}\n"
        f"Batch rules: {batch_rules}\n"
        f"Reference subject: {fallback_subject}\nReference body:\n{fallback_body}"
    )
    try:
        text = await _invoke_mail_model(instructions, prompt)
        return _subject_body_from_model(text, fallback_subject)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("AI %s generation failed: %s", mail_type, exc)
        raise HTTPException(502, "AI email generation failed. No template was substituted. Retry or select Template mode explicitly.") from exc


async def _ai_trainer_mail1(
    db: AsyncIOMotorDatabase,
    *,
    trainer_name: str,
    domain: str,
    requirement: Dict[str, Any],
    fallback_subject: str,
    fallback_body: str,
) -> Optional[Dict[str, str]]:
    """Write Mail 1 from workflow facts when the shared AI wording switch is enabled."""
    if await get_generation_mode() != "ai":
        return None
    # Keep Mail 1 grounded in the complete client scope.  The deterministic
    # parser may not have extracted every item from a naturally-written mail,
    # so include the original client request as an authoritative fact too.
    facts = {
        key: requirement.get(key) for key in (
            "technology_needed", "domain", "duration_days", "duration_hours", "duration_text",
            "training_dates", "preferred_dates", "timing", "mode", "location", "preferred_location",
            "participant_count", "audience_level", "topics", "custom_topics", "scope_text",
            "batch_flow", "requested_details", "clahan_managed_details", "toc_requested",
            "toc_action", "hands_on_lab", "lab_duration_hours", "lab_hours_per_day",
            "total_lab_duration_hours",
        ) if requirement.get(key) not in (None, "", [], {})
    }
    if _is_proposal_requirement(requirement):
        trainer_offer = _trainer_mail1_commercial_text(requirement)
        if trainer_offer:
            facts["offered_trainer_commercial"] = trainer_offer
        commercial_rule = (
            "If an offered trainer commercial is present, state only that offer. Never mention client pricing, "
            "margins, percentages, or internal calculations."
        )
    else:
        client_commercial = _client_mail1_budget_text(requirement)
        if client_commercial:
            facts["client_commercial"] = client_commercial
        commercial_rule = (
            "If a client commercial is present, state it as the client commercial taken from the client. "
            "Do not calculate or present the trainer's 70 percent share, an offered trainer commercial, a margin, "
            "or any internal allocation, and do not ask the trainer to confirm that share."
        )
    # Keep this in sync with frontend/src/utils/batchEmailRules.js.  The UI
    # previews these rules, but Mail 1 is generated by this service, so the
    # backend must provide the same policy to the model.
    batch_rule = (
        "Batch type: PROPOSAL. This is a PROPOSAL: a prospective engagement, not confirmed training. "
        "Assess client intent and supplied fields together. Upcoming does not mean proposal. "
        "Concrete domain, dates, duration and commercial amount without tentative language can establish a confirmed batch; "
        "otherwise use wording such as 'We have an upcoming requirement' or 'Please share suitable profiles'. "
        "Find suitable trainers and collect profiles and LinkedIn links as requested, then wait for client confirmation. "
        "When duration is known, show the per-day rate plus total only if the trainer daily allocation after Clahan margin "
        "and before TDS exceeds INR 13,000; otherwise show only the total engagement amount. Preserve supplied amounts and "
        "never invent a missing daily rate or total. Clahan prepares and sends commercials and ToC; do not ask the trainer "
        "to supply them. Ask about interest and feasibility using only known scope. Keep unknown dates, budget and delivery "
        "arrangements tentative. Describe a Clahan ToC or lab estimate only when the reference requires it, and call generated "
        "material proposed. Do not claim client approval, selection, an attachment, booked interview, PO or invoice unless verified. "
        "Trainer profile, CV, LinkedIn URL, experience and availability must come from supplied trainer records or replies. "
        "Never invent a profile or construct a LinkedIn URL from a name. If a requested detail is missing, request it from the trainer. "
        "Clahan prepares the requested ToC, lab cost and commercials from client scope and verified pricing."
        if _is_proposal_requirement(requirement) else
        "Batch type: CONFIRMED REQUIREMENT. This is a CONFIRMED CLIENT REQUIREMENT. The client has explicitly confirmed the engagement or supplied a training domain, "
        "concrete dates, duration and commercial amount without tentative language. Use wording such as 'We have a confirmed requirement'. "
        "Move toward trainer allocation and execution using the agreed client scope and supplied schedule. Request trainer profiles "
        "and LinkedIn links as needed. State the client commercial from the supplied facts. Do not show the trainer's 70 percent "
        "share or ask the trainer to confirm it. Preserve supplied amounts and never invent a missing commercial. Clahan prepares "
        "and sends the ToC; do not ask the trainer to supply commercials. Use a final or approved ToC where available. "
        "Check trainer availability and delivery feasibility. Request missing profile information and three dated interview options "
        "at initial outreach. Do not claim the trainer is selected, an interview is booked, a PO is signed or an invoice is paid. "
        "Describe ToC or lab attachments only when verified; do not reopen agreed commercials or disclose internal margins. "
        "Trainer profile, CV, LinkedIn URL, experience and availability must come from supplied trainer records or replies. "
        "Never invent a profile or construct a LinkedIn URL from a name. If a requested detail is missing, request it from the trainer. "
        "Clahan prepares the requested ToC, lab cost and commercials from client scope and verified pricing."
    )
    instructions = (
        "Write a concise, natural professional trainer Mail 1 for Clahan Technologies from the supplied "
        "workflow facts only. Do not use, imitate, or mention a template. Explicitly name every technology, "
        "platform, or subject requested by the client; do not replace them with a vague label such as 'the technology'. "
        "Accurately cover the client's requested scope: ask for the updated CV/profile, LinkedIn profile, relevant "
        "training experience, delivery availability, and exactly three convenient interview/discussion slots "
        "with date, time, and time zone. Ask the trainer to supply these dates; never copy fixed example dates. If the client "
        "requested a ToC, say the attached/generated ToC is to be reviewed and confirmed for delivery; do not invent its contents. "
        "Mention known lab requirements only as delivery scope, never ask the trainer to quote lab cost. "
        f"{commercial_rule} Never mention internal IDs or internal workflow. "
        "Never invent dates, rates, client names, attachments, slots, or commitments. "
        "Address the trainer by name and finish with exactly: Regards, Clahan Technologies. "
        "Return exactly: SUBJECT: <subject> followed by BODY: <body>."
    )
    prompt = (
        f"Batch-specific rules: {batch_rule}\n"
        f"Trainer: {trainer_name}\nDomain: {domain}\nTrainer-safe requirement facts: {facts}\n"
        f"Reference facts and requested actions (compose fresh wording):\n{fallback_body}\n"
        "Mail 1 non-negotiable rule: name the requested technologies and ask the trainer for three slots they are "
        "actually available for. Include this exact, clearly labelled example block only to demonstrate the format; "
        "these sample dates and times are illustrative, not proposed or booked appointments:\n"
        "Example format only; replace these with your actual availability:\n"
        f"{_sample_availability_slots()}"
    )
    try:
        text = await _invoke_mail_model(instructions, prompt)
        return _subject_body_from_model(text, fallback_subject)
    except HTTPException as exc:
        detail = str(exc.detail).lower()
        if "not configured" in detail:
            # A missing key fails this call only. Mail 1 still sends the confirmed body.
            logger.warning("Mail 1 AI call skipped because the model key is not configured")
            return None
        raise
    except Exception as exc:
        failure = _gemini_failure_context(exc)
        status = failure["status"]
        error_kind = re.sub(r"[^A-Za-z0-9_.-]", "", type(exc).__name__)[:48] or "ProviderError"
        status_text = f" HTTP {status}" if status is not None else ""
        provider_text = f" Gemini says: {failure['message']}" if failure["message"] else ""
        retry_text = f" Retry after { _format_retry_delay(failure['retry_seconds']) }." if failure["retry_seconds"] else ""
        logger.warning("AI Mail 1 generation failed (%s%s): %s", error_kind, status_text, exc)
        raise HTTPException(
            502,
            f"AI Mail 1 generation failed ({error_kind}{status_text}).{provider_text}{retry_text} No email was sent; retry or select Template mode explicitly.",
            headers={"Retry-After": str(failure["retry_seconds"])} if failure["retry_seconds"] else None,
        ) from exc


def _ensure_mail1_slot_examples(body: str) -> str:
    """Replace placeholder examples with fresh, concrete format-only examples."""
    text = str(body or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if all(f"[Your available date {index}]" in text for index in (1, 2, 3)):
        return text
    cleaned_lines: List[str] = []
    in_example_block = False
    for line in text.splitlines():
        stripped = line.strip()
        lower = stripped.lower()
        if re.search(
            r"example format|format only|placeholder examples|three slots in this format|replace the placeholders",
            lower,
        ) or lower in {"example:", "for example:"}:
            in_example_block = True
            continue
        if re.match(r"^-\s*\[your available date", lower):
            in_example_block = True
            continue
        if in_example_block:
            if not stripped or re.match(r"^-\s*(?:\[|\d{1,2}\s+[a-z]{3,9}\s+\d{4})", lower):
                continue
            in_example_block = False
        cleaned_lines.append(line.rstrip())
    text = "\n".join(cleaned_lines).strip()
    if not re.search(r"\b(?:three|3)\b.{0,100}\bslots\b", text, flags=re.IGNORECASE):
        text = f"{text}\n\n{MAIL1_SLOT_REQUEST}".strip()
    slot_examples = f"\n\n{MAIL1_SLOT_EXAMPLES}"
    closing = re.search(r"\n\s*Regards,\s*Clahan Technologies\.?\s*$", text, flags=re.IGNORECASE)
    if closing:
        return f"{text[:closing.start()].rstrip()}{slot_examples}{text[closing.start():]}"
    return f"{text.rstrip()}{slot_examples}"


def _insert_before_signature(body: str, note: str) -> str:
    """Keep attachment/next-step notes inside the message, before its sign-off."""
    text = _clean(body)
    closing = re.search(r"\n\s*Regards,\s*\n\s*Clahan Technologies\.?", text, flags=re.IGNORECASE)
    if closing:
        return f"{text[:closing.start()].rstrip()}\n\n{note.strip()}\n\n{text[closing.start():].lstrip()}"
    return f"{text.rstrip()}\n\n{note.strip()}"


def _normalize_trainer_mail1_body(body: str) -> str:
    """Remove repeated blocks and cap generated slot examples at three."""
    paragraphs = [part.strip() for part in re.split(r"\n\s*\n", _clean(body)) if part.strip()]
    unique: List[str] = []
    seen = set()
    for paragraph in paragraphs:
        key = re.sub(r"\s+", " ", paragraph).strip().lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(paragraph)
    text = "\n\n".join(unique)
    slot_line = re.compile(r"^\s*-\s*\d{1,2}\s+[A-Za-z]+\s+\d{4},", flags=re.IGNORECASE)
    kept_lines: List[str] = []
    slot_count = 0
    for line in text.splitlines():
        if slot_line.search(line):
            slot_count += 1
            if slot_count > 3:
                continue
        kept_lines.append(line)
    return "\n".join(kept_lines).strip()


def _dated_slot_option_count(slot_text: Any, structured_slots: Optional[List[Dict[str, Any]]] = None) -> int:
    """Count complete, client-facing interview options; exactly three are required."""
    if structured_slots:
        slot_text = "\n".join(
            f"{slot.get('date_display') or slot.get('date', '')} {slot.get('time_display') or slot.get('time', '')}"
            for slot in structured_slots)
    date_pattern = re.compile(
        r"\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d{1,2}\s*[/-]\s*\d{1,2}(?:\s*[/-]\s*\d{2,4})?\b|"
        r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*(?:\s+\d{4})?\b",
        flags=re.IGNORECASE,
    )
    time_pattern = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b|\b(\d{1,2}):(\d{2})\b", flags=re.IGNORECASE)
    chunks = [part.strip() for part in re.split(r"[\r\n;]+", _clean(slot_text)) if part.strip()]
    options = set()
    for chunk in chunks:
        date_match, time_match = date_pattern.search(chunk), time_pattern.search(chunk)
        if not date_match or not time_match:
            continue
        date_text = re.sub(r"(?<=\d)(st|nd|rd|th)\b", "", date_match.group(), flags=re.I)
        date_text = re.sub(r"\s*([/-])\s*", r"\1", date_text)
        parsed_date = None
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%d %B %Y", "%d %b %Y", "%d/%m", "%d-%m", "%d %B", "%d %b"):
            try:
                parsed_date = datetime.strptime(date_text, fmt)
                if "%Y" not in fmt and "%y" not in fmt:
                    parsed_date = parsed_date.replace(year=datetime.now(LOCAL_TZ).year)
                break
            except ValueError:
                continue
        if not parsed_date:
            continue
        hour = int(time_match.group(1) or time_match.group(4))
        minute = int(time_match.group(2) or time_match.group(5) or 0)
        am_pm = (time_match.group(3) or "").lower()
        if minute > 59 or (am_pm and not 1 <= hour <= 12) or (not am_pm and hour > 23):
            continue
        if am_pm:
            hour = hour % 12 + (12 if am_pm == "pm" else 0)
        # A client handoff must contain three slots that are still selectable.
        start = datetime.combine(parsed_date.date(), datetime.min.time()).replace(hour=hour, minute=minute)
        earliest_allowed = datetime.now(LOCAL_TZ).replace(tzinfo=None) + timedelta(minutes=15)
        if start <= earliest_allowed:
            continue
        options.add((parsed_date.date(), hour, minute))
    return len(options)


def _format_client_slot_lines(slot_text: str) -> str:
    lines = [line.strip().strip("*").strip() for line in str(slot_text or "").splitlines() if line.strip()]
    return "\n".join(f"*{line}*" for line in lines)


def _client_topic_phrases(value: Any) -> List[str]:
    """Split a client topic list into the subjects a ToC can be prepared from."""
    if isinstance(value, (list, tuple, set)):
        phrases: List[str] = []
        for item in value:
            phrases.extend(_client_topic_phrases(item))
        return phrases
    text = _clean(value)
    if not text:
        return []
    from shared.toc_quality import normalize_topic
    phrases: List[str] = []
    for part in re.split(r"[,;\n]+", text):
        part = _clean(part).strip(" .-")
        # Oxford-comma lists leave the conjunction at the start of the final part.
        part = re.sub(r"^(?:and|&)\s+", "", part, flags=re.IGNORECASE)
        pieces = [piece.strip(" .-") for piece in re.split(r"\s+\band\b\s+", part, flags=re.IGNORECASE)]
        # Keep a phrase whose known name uses the "and" whole
        # ("Continuous Integration and Continuous Delivery" is CI/CD).
        if len(pieces) > 1 and normalize_topic(part) != " and ".join(normalize_topic(piece) for piece in pieces):
            pieces = [part]
        phrases.extend(piece for piece in pieces if piece)
    return phrases


def _confirmed_training_duration_days(requirement: Dict[str, Any]) -> Optional[float]:
    """Return the stated training duration; never invent one for a ToC."""
    from shared.requirement_duration import training_duration

    duration = training_duration(requirement).get("duration_days")
    try:
        duration = float(duration)
    except (TypeError, ValueError):
        return None
    # Matches the TOC API (1 to 100 days); lab-cost workbooks still support 1 to 30 days.
    return duration if 1 <= duration <= 100 else None


def _recommend_training_duration_days(domain: str, level: str, requested_topics: List[str]):
    """Pick the shortest level-curriculum plan that covers the named scope.

    This is used only when the client did not state a duration. Explicit client
    durations always win. Dataset-backed courses keep their authored level
    progression and capstone; unsupported courses still wait for a duration.
    """
    from app.level_curriculum import LEVELS, get_level_course
    from app.topic_planner import plan_requested_topics, requested_topic_list

    normalized_level = str(level or "intermediate").strip().lower()
    normalized_level = {
        "basic": "beginner", "foundation": "beginner", "foundational": "beginner",
        "expert": "advanced",
    }.get(normalized_level, normalized_level)
    if normalized_level not in LEVELS:
        normalized_level = "intermediate"
    course = get_level_course(domain)
    track = ((course or {}).get("levels") or {}).get(normalized_level) or {}
    full_days = len(track.get("days") or [])
    if not full_days:
        return None, "No authored level curriculum is available to estimate a safe day count."

    topics = requested_topic_list("; ".join(requested_topics), domain)
    if not topics:
        return full_days, (
            f"No narrower topic scope or duration was stated; the proposal uses the full "
            f"{full_days}-day {normalized_level} curriculum and its capstone."
        )

    minimum = min(5, full_days)
    for days in range(minimum, full_days + 1):
        plan = plan_requested_topics(domain, "; ".join(topics), days, normalized_level)
        if plan and not plan.get("missing") and not plan.get("not_scheduled"):
            return days, (
                f"The curriculum scope planner selected {days} days to cover all "
                f"{len(topics)} named topic(s) at {normalized_level} level, including the capstone."
            )
    return full_days, (
        f"The full {full_days}-day {normalized_level} curriculum is needed to cover the named scope and capstone."
    )


def _confirmed_training_dates(requirement: Dict[str, Any]) -> str:
    """Return actual training dates only; shortlist placeholders are not confirmation."""
    extracted = requirement.get("extracted") if isinstance(requirement.get("extracted"), dict) else {}
    for source in (requirement, extracted):
        for key in ("training_dates", "dates", "date_range", "training_date", "preferred_dates", "date_time_text"):
            value = _clean(source.get(key))
            if not value or re.search(r"to be confirmed|\btbc\b|\btbd\b|not confirmed|unknown|flexible", value, re.I):
                continue
            confirmed_flag = source.get("training_dates_confirmed", source.get("dates_confirmed"))
            if confirmed_flag is False:
                continue
            return value
        start = _clean(source.get("timeline_start"))
        end = _clean(source.get("timeline_end"))
        if start and end:
            confirmed_flag = source.get("training_dates_confirmed", source.get("dates_confirmed"))
            if confirmed_flag is not False and not re.search(r"to be confirmed|\btbc\b|\btbd\b|unknown|flexible", f"{start} {end}", re.I):
                return f"{start} to {end}"
    return ""


async def _curriculum_request(path: str, payload: Optional[Dict[str, Any]] = None, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    curriculum_url = settings.CURRICULUM_SERVICE_URL.rstrip("/")
    headers = {"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN}
    async with httpx.AsyncClient(timeout=300) as client:
        response = await client.request(
            "POST" if payload is not None else "GET",
            f"{curriculum_url}/api/v1/toc/internal/{path.lstrip('/')}",
            json=payload,
            params=params,
            headers=headers,
        )
    response.raise_for_status()
    result = response.json()
    return result if isinstance(result, dict) else {}


async def _required_curriculum_topics(domain: str, duration: Optional[float], custom_topics: str = "", topic_only: bool = False) -> List[str]:
    result = await _curriculum_request("required-technologies", {
        "domain": domain,
        "duration_days": duration,
        "custom_topics": custom_topics,
        "topic_only": topic_only,
    })
    topics = result.get("technologies")
    return [str(item).strip() for item in topics if str(item).strip()] if isinstance(topics, list) else []


async def _build_toc(requirement: Dict[str, Any], trainer: Dict[str, Any], db: AsyncIOMotorDatabase) -> Optional[Dict[str, Any]]:
    try:
        generation_mode = await get_generation_mode()
        domain = _clean(requirement.get("technology_needed") or requirement.get("domain") or requirement.get("title") or requirement.get("job_title") or "Training")
        from shared.requirement_duration import training_duration
        duration_inputs = training_duration(requirement)
        duration = _confirmed_training_duration_days(requirement)
        extracted = requirement.get("extracted") if isinstance(requirement.get("extracted"), dict) else {}
        topic_sources = [requirement, extracted]
        explicit_topics: List[str] = []
        for source in topic_sources:
            for key in ("skills", "required_skills", "requested_topics", "topics", "custom_topics"):
                explicit_topics.extend(_client_topic_phrases(source.get(key)))
        explicit_topics = list(dict.fromkeys(value for value in explicit_topics if value))
        duration_basis = "Client-confirmed duration."
        if duration is None:
            level = _clean(requirement.get("level") or requirement.get("audience_level") or requirement.get("participant_level") or "intermediate")
            requirement_text = "\n".join(
                _clean(source.get(key))
                for source in topic_sources
                for key in ("client_requirement_text", "requirement_source_text", "original_body", "client_request", "description", "body")
                if _clean(source.get(key))
            )
            inferred_topics = await _required_curriculum_topics(
                domain, None, custom_topics=requirement_text, topic_only=True,
            ) if requirement_text else []
            duration, duration_basis = _recommend_training_duration_days(
                domain, level, list(dict.fromkeys(explicit_topics + inferred_topics))
            )
            if duration is None:
                logger.info(
                    "Deferring ToC generation for %s because no duration and no authored level curriculum are available",
                    _clean(requirement.get("requirement_id")),
                )
                return None
        training_dates = (
            _clean(requirement.get("training_dates"))
            or " to ".join(part for part in [requirement.get("timeline_start"), requirement.get("timeline_end")] if part)
            or _clean(requirement.get("preferred_dates"))
        )
        # Let the TOC planner see every explicitly requested topic before it
        # loads a generic domain curriculum. This prevents unrelated default
        # platforms from displacing the client's stated scope.
        domain_topics = await _required_curriculum_topics(domain, duration)
        detected_topics = await _required_curriculum_topics(domain, duration, custom_topics="; ".join(explicit_topics))
        # Keep the client's ordering visible: domain first, then explicitly
        # requested topics, followed by any supporting topics inferred for a
        # coherent curriculum.
        # The domain itself may contain meaningful scope (for example,
        # "DevOps including AWS and Azure"). Keep those client-stated topics
        # even when the curriculum service has no extracted technology list.
        domain_topic_source = re.sub(
            r"\b(?:including|such as|for example|e\.g\.)\b", ",", domain, flags=re.IGNORECASE,
        )
        topics = _client_topic_phrases(domain_topic_source) + domain_topics + explicit_topics + detected_topics
        for key in ("skills", "required_skills", "requested_topics"):
            value = requirement.get(key)
            topics.extend(value if isinstance(value, list) else [value] if value else [])
        # A confirmed batch often arrives with only a topic list plus duration,
        # mode, and lab hours. Those topics are the scope the ToC is built from.
        for source in topic_sources:
            for key in ("topics", "custom_topics"):
                topics.extend(_client_topic_phrases(source.get(key)))
        topics = list(dict.fromkeys(str(value).strip() for value in topics if str(value or "").strip()))
        client_context_fields = (
            "client_company", "client_name", "client_industry", "client_domain",
            "company_profile", "company_context", "client_business_context",
            "business_context", "client_goals", "business_challenges", "client_notes",
        )
        personalization_lines = [
            f"{key.replace('_', ' ').title()}: {_clean(source.get(key))}"
            for source in topic_sources
            for key in client_context_fields
            if _clean(source.get(key))
        ]
        client_brief = next((
            _clean(source.get(key))
            for source in topic_sources
            for key in ("client_requirement_text", "requirement_source_text", "original_body", "client_request")
            if _clean(source.get(key))
        ), "")
        if client_brief:
            personalization_lines.append("Original client brief (scope evidence): " + client_brief[:5000])
        personalization_lines = list(dict.fromkeys(personalization_lines))
        regeneration_feedback = requirement.get("_toc_regeneration_feedback") or []
        if isinstance(regeneration_feedback, str):
            regeneration_feedback = [regeneration_feedback]
        if regeneration_feedback:
            feedback_text = "; ".join(
                _clean(item) for item in regeneration_feedback if _clean(item)
            )
            if feedback_text:
                personalization_lines.append(
                    "AUTOMATIC REGENERATION: Correct these quality failures while preserving the client scope: "
                    + feedback_text[:2000]
                )
        client_notes = "\n".join(personalization_lines)[:8000]
        toc_req = {
            "domain": domain,
            "duration_days": duration,
            "level": _clean(requirement.get("level") or requirement.get("audience_level") or requirement.get("participant_level") or "intermediate"),
            "requirement_id": _clean(requirement.get("requirement_id")),
            "trainer_id": _clean(trainer.get("trainer_id")),
            "trainer_name": _clean(trainer.get("name") or trainer.get("trainer_name")),
            "mode": _clean(requirement.get("mode") or "Online") or "Online",
            "audience_level": _clean(requirement.get("audience_level") or requirement.get("participant_level")),
            "training_dates": training_dates,
            "timing": _clean(requirement.get("timing") or requirement.get("session_timing")),
            # Default to three training hours when no daily training hours were supplied.
            # Lab hours describe the lab environment and should not override training hours.
            "hours_per_day": duration_inputs.get("hours_per_day") or 7,
            "participant_count": _safe_int(requirement.get("participant_count") or requirement.get("participants"), 0) or None,
            "cloud_provider": _clean(requirement.get("cloud_provider")),
            "cloud_region": _clean(requirement.get("cloud_region") or requirement.get("region")),
            "lab_type": _clean(requirement.get("lab_type") or requirement.get("lab_environment_type")),
            # Follow the same pipeline-wide AI switch as the Shortlist UI.
            "generation_mode": generation_mode,
            "custom_topics": "; ".join(topics),
            "client_notes": client_notes or _clean(requirement.get("notes") or requirement.get("description")),
        }
        saved = None
        if (
            toc_req["requirement_id"]
            and not _has_client_supplied_toc(requirement)
            and not requirement.get("_force_toc_regeneration")
        ):
            saved_result = await _curriculum_request(
                f"saved-agenda/{toc_req['requirement_id']}",
                params={
                    "toc_id": str(requirement.get("toc_id") or extracted.get("generated_toc_id") or extracted.get("toc_id") or "")
                },
            )
            saved = saved_result.get("agenda") or None
        toc_data = (saved or {}).get("toc")
        if not toc_data:
            response = await _curriculum_request("generate", toc_req)
            toc_data = response.get("toc_data") or response.get("toc")
        if not toc_data:
            return None
        toc_data = dict(toc_data)
        pipeline_page = _clean(requirement.get("pipeline_page")).lower()
        pipeline_target = _clean(requirement.get("pipeline_target")).lower()
        batch_flow = _clean(
            requirement.get("batch_flow") or requirement.get("batch_type") or requirement.get("requirement_type")
        ).lower()
        if pipeline_page == "shortlist1" or (
            pipeline_page not in {"shortlist", "linkedin-pipeline", "linkedin_pipeline"}
            and not _is_proposal_requirement(requirement)
            and ("confirmed" in batch_flow or (not batch_flow and pipeline_target == "shortlist1"))
        ):
            # Override older saved ToCs as well as newly generated ones at the
            # confirmed client handoff boundary.
            toc_data["excel_layout"] = "confirmed_batch"
        quality = toc_data.get("quality") or {}
        evaluation = quality.get("content_evaluation") or {}
        if (
            quality.get("status") == "requires_review"
            and not quality.get("validation_errors")
            and not quality.get("missing_requested_topics")
            and not evaluation.get("blocking_issues")
            and evaluation.get("status") != "fail"
        ):
            quality.update({"automatic_review": True, "reviewed_by": "automatic_quality_review"})
            toc_data["quality"] = quality
        client_toc_topics = _client_supplied_toc_topics(requirement)
        if client_toc_topics:
            # This object is used only by the lab-cost engine.  Preserve the
            # client agenda line items as the cost source instead of pricing a
            # newly invented curriculum.
            for index, day in enumerate(toc_data.get("days") or []):
                source_topic = client_toc_topics[index] if index < len(client_toc_topics) else client_toc_topics[-1]
                day.clear()
                day["day"] = index + 1
                day["focus_area"] = source_topic
                day["title"] = f"Day {day.get('day') or index + 1}: {source_topic}"
                day["category"] = source_topic
                day["client_toc_source"] = True
            toc_data["source"] = "client_supplied_toc"
            toc_data["client_toc_topics"] = client_toc_topics
        trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name"))
        if trainer_name:
            toc_data.setdefault("trainer_name", trainer_name)
        toc_data.setdefault("domain", domain)
        toc_data.setdefault("duration_days", duration)
        toc_data["duration_selection"] = {
            "source": "client_confirmed" if _confirmed_training_duration_days(requirement) is not None else "curriculum_scope_planner",
            "status": "confirmed" if _confirmed_training_duration_days(requirement) is not None else "proposed",
            "days": int(math.ceil(duration)),
            "basis": duration_basis,
        }
        return toc_data
    except Exception:
        logger.exception("Failed to build TOC")
        return None


async def _generate_toc_pdf(toc: Dict[str, Any]) -> Optional[bytes]:
    title = toc.get("title", "Training Programme")
    html = build_toc_html(toc)

    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.post(
            f"{DOC_SVC}/api/v1/documents/pdf/html-to-pdf",
            params={"filename": f"{title}.pdf"},
            content=html,
            headers={"Content-Type": "text/html"},
        )
    if r.status_code >= 400:
        logger.error("TOC PDF generation failed: %s", r.text[:300])
        return None
    return r.content


async def _generate_trainer_profile_pdf(trainer: Dict[str, Any], technology: str) -> Optional[bytes]:
    """Create a client-ready profile attachment from the vetted trainer record."""
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name")) or "Trainer"
    def value_text(value: Any) -> str:
        if isinstance(value, dict):
            return " - ".join(_clean(part) for part in value.values() if _clean(part))
        return _clean(value)

    def section(title: str, value: Any, fallback: str = "") -> str:
        items = [value_text(item) for item in _as_list(value) if value_text(item)]
        if not items and fallback:
            items = [fallback]
        if not items:
            return f'<section><div class="label">{escape(title)}</div><div class="value muted">Not available in verified trainer data.</div></section>'
        content = "".join(f"<li>{escape(item)}</li>" for item in items)
        return f'<section><div class="label">{escape(title)}</div><div class="value"><ul class="detail-list">{content}</ul></div></section>'

    email = _clean(trainer.get("email") or trainer.get("trainer_email"))
    phone = _clean(trainer.get("phone") or trainer.get("mobile") or trainer.get("contact_number"))
    location = _clean(trainer.get("location") or trainer.get("current_location"))
    linkedin = _clean(trainer.get("linkedin") or trainer.get("linkedin_url") or trainer.get("linkedin_profile"))
    experience_years = _clean(trainer.get("experience_years") or trainer.get("experience_raw"))
    summary = _clean(trainer.get("summary") or trainer.get("bio") or trainer.get("professional_summary"))
    skills = [_clean(value) for value in _as_list(trainer.get("skills") or trainer.get("technologies")) if _clean(value)]
    primary_role = _clean(trainer.get("title") or trainer.get("role_designation") or f"{technology} Trainer")
    contact_items = [value for value in (email, location, phone, linkedin) if value]
    contact_html = "".join(f"<span>{escape(value)}</span>" for value in contact_items)
    skill_html = "".join(f'<span class="skill">{escape(skill)}</span>' for skill in skills)
    approved_bullets = [
        _clean(value) for value in _as_list(trainer.get("approved_profile_bullets")) if _clean(value)
    ] if trainer.get("profile_enhancement_status") == "approved" else []
    evidence_items = _client_profile_evidence_items(trainer, technology)
    evidence_html = section("Verified Requirement Fit", evidence_items)
    enhancement_html = ""
    if approved_bullets:
        bullet_items = "".join(f"<li>{escape(value)}</li>" for value in approved_bullets)
        enhancement_html = (
            '<section><div class="label">Requirement-Aligned Highlights</div><div class="value">'
            '<p class="note">Reviewed for this client requirement and supported by profile or trainer-confirmed evidence.</p>'
            f'<ul class="detail-list">{bullet_items}</ul></div></section>'
        )
    experience_html = section("Employment / Training History", trainer.get("experience") or trainer.get("work_experience") or trainer.get("employment_history") or trainer.get("training_experience"))
    projects_html = section("Relevant Projects / Implementation Experience", trainer.get("projects") or trainer.get("implementation_experience") or trainer.get("project_experience"))
    certifications_html = section("Certifications", trainer.get("certifications"))
    education_html = section("Education", trainer.get("education") or trainer.get("qualifications"))
    experience_meta_html = f'<div class="meta">Experience: {escape(experience_years)}</div>' if experience_years else ""
    summary_html = (
        f'<section><div class="label">Profile</div><div class="value"><p class="summary">{escape(summary)}</p></div></section>'
        if summary
        else '<section><div class="label">Profile</div><div class="value muted">Not available in verified trainer data.</div></section>'
    )
    skills_html = (
        f'<section><div class="label">Skills</div><div class="value"><div class="skills">{skill_html}</div></div></section>'
        if skill_html
        else '<section><div class="label">Skills</div><div class="value muted">Not available in verified trainer data.</div></section>'
    )
    availability = _clean(trainer.get("availability") or trainer.get("available_dates") or trainer.get("availability_text") or trainer.get("slot_reply_text"))
    availability_html = (
        f'<section><div class="label">Availability / Interview Slots</div><div class="value"><p class="summary">{escape(availability)}</p></div></section>'
        if availability
        else '<section><div class="label">Availability / Interview Slots</div><div class="value muted">Pending trainer-confirmed slots.</div></section>'
    )
    if not any((summary, skills, experience_html, projects_html, certifications_html, education_html, approved_bullets)):
        return None
    html = (
        "<html><head><meta charset='utf-8'><style>"
        "@page{size:Letter;margin:12mm 14mm;}*{box-sizing:border-box;}"
        "body{font-family:Arial,Helvetica,sans-serif;color:#252525;font-size:9.5pt;line-height:1.42;margin:0;background:#fff;}"
        ".masthead{border-bottom:3px solid #2e2e2e;padding-bottom:5mm;margin-bottom:3mm;}"
        "h1{font-size:24pt;font-weight:700;letter-spacing:0;margin:0 0 2mm;color:#111;}"
        ".role{font-size:11pt;color:#555;margin:0 0 3mm;}"
        ".contact{font-size:8.7pt;color:#333;border-top:1px solid #d8d8d8;padding-top:2mm;}"
        ".contact span:not(:last-child):after{content:' | ';color:#888;margin:0 2mm;}"
        ".document-label{text-align:right;font-size:8pt;letter-spacing:1.5px;color:#777;text-transform:uppercase;margin-bottom:5mm;}"
        "section{display:grid;grid-template-columns:22% 78%;gap:5mm;border-bottom:1px solid #e2e2e2;"
        "padding:4mm 0;break-inside:avoid;}"
        ".label{font-size:8.4pt;letter-spacing:1.2px;text-transform:uppercase;font-weight:700;color:#111;}"
        ".value{min-width:0;}.summary{margin:0;white-space:pre-line;}.meta{color:#555;font-size:9pt;margin:0 0 1mm;}"
        ".skills{display:flex;flex-wrap:wrap;gap:5px;}.skill{border:1px solid #cfc8bb;"
        "display:inline-block;font-size:8.5pt;padding:2px 7px;color:#333;background:#fff;}"
        ".detail-list{margin:0;padding-left:18px;}.detail-list li{margin:0 0 3mm;white-space:pre-line;}"
        ".note,.muted{color:#666;font-size:8.2pt;margin:0 0 3mm;}.footer-note{color:#666;font-size:7.6pt;margin-top:5mm;}"
        "</style></head><body>"
        f'<header class="masthead"><h1>{escape(trainer_name)}</h1><p class="role">{escape(primary_role)}</p>'
        f'{experience_meta_html}<div class="contact">{contact_html}</div></header>'
        '<div class="document-label">Client Aligned Trainer Profile</div><main>'
        f"{summary_html}{evidence_html}{experience_html}{projects_html}{skills_html}{enhancement_html}{certifications_html}{education_html}{availability_html}"
        '<p class="footer-note">Client-specific presentation copy. Generated only from stored trainer data, CV extraction, or trainer-confirmed details.</p>'
        "</main>"
        "</body></html>"
    )
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{DOC_SVC}/api/v1/documents/pdf/html-to-pdf",
                params={"filename": f"{trainer_name} Trainer Profile.pdf"},
                content=html,
                headers={"Content-Type": "text/html"},
            )
        if response.status_code >= 400 or not response.content:
            logger.error("Trainer profile PDF generation failed: %s", response.text[:300])
            return None
        return response.content
    except Exception:
        logger.exception("Failed to generate trainer profile PDF")
        return None


def _submitted_resume_suits_requirement(
    submitted_resume: Optional[Dict[str, Any]],
    trainer: Dict[str, Any],
    technology: str,
) -> bool:
    if not submitted_resume:
        return False
    approved_bullets = [
        _clean(value) for value in _as_list(trainer.get("approved_profile_bullets")) if _clean(value)
    ] if trainer.get("profile_enhancement_status") == "approved" else []
    if approved_bullets:
        return True
    technology_tokens = _technology_tokens(technology)
    if not technology_tokens:
        return True
    evidence_text = _norm([
        submitted_resume.get("extracted_text"),
        submitted_resume.get("parsed_text"),
        submitted_resume.get("resume_text"),
        submitted_resume.get("text"),
    ])
    if not evidence_text:
        evidence_text = _profile_text(trainer)
    return all(token in evidence_text for token in technology_tokens)


def _profile_requirement_score(profile_text: Any, technology: str) -> float:
    """Score a profile only from the evidence it actually contains.

    The score is used to choose between Clahan's saved trainer record and a
    newer CV supplied by the trainer.  A tie deliberately keeps the saved
    profile because its fields have already been reviewed by the platform.
    """
    text = _norm(profile_text)
    if not text:
        return 0.0
    tokens = _technology_tokens(technology)
    topic_coverage = sum(token in text for token in tokens) / max(len(tokens), 1)
    experience = 15.0 if re.search(r"\b\d+(?:\.\d+)?\+?\s*(?:years?|yrs?)\b", text) else 0.0
    delivery = 15.0 if re.search(r"\b(?:train(?:ed|ing|er)?|facilitat\w*|deliver\w*|corporate training)\b", text) else 0.0
    projects = 12.0 if re.search(r"\b(?:project|implementation|implemented|deployment|migration|client)\b", text) else 0.0
    credentials = 5.0 if re.search(r"\b(?:certif\w*|linkedin|education|qualification)\b", text) else 0.0
    evidence_depth = min(8.0, len(text) / 1000.0 * 8.0)
    return round(min(100.0, 45.0 * topic_coverage + experience + delivery + projects + credentials + evidence_depth), 1)


def _profile_attachment_subtype(filename: str) -> str:
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    return {
        "pdf": "pdf",
        "doc": "msword",
        "docx": "vnd.openxmlformats-officedocument.wordprocessingml.document",
    }.get(suffix, "octet-stream")


def _requested_evidence_attachment(attachment: Dict[str, Any], label: str, trainer_name: str) -> Optional[Dict[str, str]]:
    """Return a readable requested document only when it names this trainer."""
    filename = re.sub(r"[\r\n\\\\/]+", "_", _clean(attachment.get("filename") or attachment.get("original_filename")))[:160]
    if not filename.lower().endswith((".pdf", ".doc", ".docx")):
        return None
    raw = attachment.get("original_file")
    encoded = attachment.get("content_base64")
    try:
        content = bytes(raw) if raw else base64.b64decode(str(encoded or ""), validate=True)
    except (TypeError, ValueError):
        return None
    if not content or len(content) > 8 * 1024 * 1024 or not matching_document(attachment, label, trainer_name):
        return None
    return {
        "filename": filename,
        "content_base64": base64.b64encode(content).decode(),
        "subtype": _profile_attachment_subtype(filename),
    }


async def _requested_trainer_evidence(
    db: AsyncIOMotorDatabase, requirement_id: str, trainer: Dict[str, Any], labels: List[str], trainer_name: str,
) -> List[Dict[str, str]]:
    """Find one type-and-name matched document per client request."""
    if not labels:
        return []
    trainer_id = _clean(trainer.get("trainer_id"))
    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email"))
    if not trainer_email:
        return []
    messages = await get_client_messages_for_trainer(requirement_id, trainer_id, trainer_email, limit=20)
    matched: Dict[str, Dict[str, str]] = {}
    for message in messages:
        for attachment in message.get("attachments") or []:
            if not isinstance(attachment, dict):
                continue
            for label in labels:
                if label not in matched:
                    candidate = _requested_evidence_attachment(attachment, label, trainer_name)
                    if candidate:
                        matched[label] = candidate
    return [matched[label] for label in labels if label in matched]


def _profile_candidate_from_attachment(
    attachment: Dict[str, Any],
    technology: str,
    *,
    source: str,
) -> Optional[Dict[str, Any]]:
    """Return a safe candidate only when its file bytes and evidence exist."""
    filename = re.sub(r"[\r\n\\/]+", "_", _clean(attachment.get("filename") or attachment.get("original_filename")))[:160]
    if not filename.lower().endswith((".pdf", ".doc", ".docx")):
        return None
    encoded = attachment.get("content_base64")
    raw = attachment.get("original_file")
    try:
        content = bytes(raw) if raw else base64.b64decode(str(encoded or ""), validate=True)
    except (TypeError, ValueError):
        return None
    if not content or len(content) > 8 * 1024 * 1024:
        return None
    analysis = attachment.get("analysis") if isinstance(attachment.get("analysis"), dict) else {}
    text = "\n".join(_clean(attachment.get(key)) for key in (
        "extracted_text", "parsed_text", "resume_text", "text",
    ) if _clean(attachment.get(key))) or _clean(analysis.get("extracted_text"))
    score = _profile_requirement_score(text, technology)
    # A PDF/DOCX can be forwarded even when extraction is sparse, but only
    # after it has at least been identified as a CV/profile by the sender.
    is_profile = (
        _clean(attachment.get("attachment_type")).lower() == "cv"
        or _clean(analysis.get("attachment_type")).lower() == "cv"
        or bool(re.search(r"\b(?:cv|resume|profile)\b", filename, re.IGNORECASE))
    )
    if not is_profile:
        return None
    return {
        "source": source,
        "score": score,
        "filename": filename,
        "content": content,
        "subtype": _profile_attachment_subtype(filename),
    }


async def _select_client_profile(
    db: AsyncIOMotorDatabase,
    trainer: Dict[str, Any],
    requirement_id: str,
    technology: str,
) -> Dict[str, Any]:
    """Choose the strongest requirement aligned profile for client delivery."""
    database_score = _profile_requirement_score(_profile_text(trainer), technology)
    selected: Dict[str, Any] = {"source": "database", "score": database_score}
    trainer_id = _clean(trainer.get("trainer_id"))
    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email"))
    candidates: List[Dict[str, Any]] = []

    if trainer_id:
        upload_page = await request_resume_evidence(
            "GET", "/api/v1/resume-uploads/internal/uploads",
            params={"page": 1, "page_size": 5, "trainer_id": trainer_id,
                    "exclude_trainer_registration": True, "include_file_metadata": True},
        )
        for metadata in upload_page.get("uploads") or []:
            try:
                content, content_type, _ = await download_resume_file(str(metadata.get("upload_id") or ""))
            except HTTPException:
                logger.exception("Could not retrieve trainer resume %s for shortlist matching", metadata.get("upload_id"))
                continue
            attachment = {
                "upload_id": metadata.get("upload_id"),
                "filename": metadata.get("filename") or metadata.get("original_filename"),
                "content_type": content_type,
                "original_file": content,
                "extracted_text": metadata.get("extracted_text") or "",
                "parsed_text": metadata.get("parsed_text") or "",
                "resume_text": metadata.get("resume_text") or "",
                "text": metadata.get("text") or "",
                "attachment_type": "cv",
            }
            candidate = _profile_candidate_from_attachment(attachment, technology, source="trainer_upload")
            if candidate:
                candidates.append(candidate)

    messages = await get_client_messages_for_trainer(requirement_id, trainer_id, trainer_email, limit=10)
    for message in messages:
        for attachment in message.get("attachments") or []:
            if isinstance(attachment, dict):
                candidate = _profile_candidate_from_attachment(
                    attachment, technology, source="trainer_email_attachment",
                )
                if candidate:
                    candidates.append(candidate)

    # Strictly greater retains the reviewed database profile on an equal fit.
    if candidates:
        best = max(candidates, key=lambda item: item["score"])
        if best["score"] > database_score:
            selected = best
    return selected


def _edit_submitted_trainer_pdf(
    original_pdf: bytes,
    trainer: Dict[str, Any],
    technology: str,
) -> Optional[bytes]:
    """Return a client-specific copy of the submitted PDF; original pages remain byte-content intact."""
    approved_bullets = [
        _clean(value) for value in _as_list(trainer.get("approved_profile_bullets")) if _clean(value)
    ] if trainer.get("profile_enhancement_status") == "approved" else []
    if not original_pdf or not approved_bullets:
        return original_pdf or None
    try:
        import fitz

        document = fitz.open(stream=original_pdf, filetype="pdf")
        if document.page_count < 1:
            return None
        source_page = document[document.page_count - 1]
        width, height = source_page.rect.width, source_page.rect.height
        trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name")) or "Trainer"
        chunks = [approved_bullets[index:index + 7] for index in range(0, len(approved_bullets), 7)]
        for page_number, chunk in enumerate(chunks, 1):
            page = document.new_page(width=width, height=height)
            continuation = " (continued)" if page_number > 1 else ""
            margin = 48
            page.insert_textbox(
                fitz.Rect(margin, margin, width - margin, 92),
                f"Requirement-Aligned Profile Addendum{continuation}",
                fontsize=19, fontname="hebo", color=(0.09, 0.15, 0.33),
            )
            page.draw_line((margin, 98), (width - margin, 98), color=(0.15, 0.39, 0.92), width=2)
            page.insert_textbox(
                fitz.Rect(margin, 112, width - margin, 150),
                f"{trainer_name}\n{technology} requirement",
                fontsize=11, fontname="hebo", color=(0.14, 0.2, 0.3), lineheight=1.35,
            )
            notice_rect = fitz.Rect(margin, 166, width - margin, 228)
            page.draw_rect(notice_rect, color=(0.8, 0.84, 0.9), fill=(0.97, 0.98, 0.99), width=0.7)
            page.insert_textbox(
                fitz.Rect(margin + 10, 176, width - margin - 10, 220),
                "This client-specific addendum contains only reviewed additions supported by the submitted "
                "profile or explicit trainer confirmation. The original resume pages preceding this addendum "
                "have not been rewritten.",
                fontsize=9, fontname="helv", color=(0.3, 0.37, 0.48), lineheight=1.35,
            )
            page.insert_text((margin, 258), "APPROVED HIGHLIGHTS", fontsize=12, fontname="hebo", color=(0.09, 0.15, 0.33))
            page.draw_line((margin, 268), (width - margin, 268), color=(0.8, 0.84, 0.9), width=0.7)
            y = 286
            for bullet in chunk:
                page.insert_text((margin + 2, y + 9), chr(8226), fontsize=11, fontname="symb", color=(0.15, 0.39, 0.92))
                page.insert_textbox(
                    fitz.Rect(margin + 18, y, width - margin, y + 58),
                    bullet, fontsize=10.5, fontname="helv", color=(0.14, 0.2, 0.3), lineheight=1.4,
                )
                y += 66
            page.insert_text(
                (margin, height - 36),
                "Client-specific copy - trainer master resume preserved unchanged",
                fontsize=7.5, fontname="helv", color=(0.4, 0.47, 0.58),
            )
        output = document.tobytes(garbage=4, deflate=True)
        document.close()
        return output
    except Exception:
        logger.exception("Failed to edit submitted trainer PDF")
        return None


async def _sync_shortlist_with_trainers(
    db: AsyncIOMotorDatabase,
    requirement: Dict[str, Any],
    existing: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    req_id = requirement.get("requirement_id")
    if not req_id:
        raise HTTPException(400, "Requirement id missing")

    client_emails = {
        _clean(value).lower()
        for value in (
            requirement.get("client_email"),
            requirement.get("contact_email"),
            requirement.get("email"),
        )
        if _clean(value)
    }
    all_trainers = await db["trainers"].find({}, {"_id": 0}).to_list(10000)
    available_trainers = [
        trainer for trainer in all_trainers
        if (
            _clean(trainer.get("status")).lower() not in EXCLUDED_TRAINER_STATUSES
            and _clean(trainer.get("email") or trainer.get("trainer_email")).lower() not in client_emails
        )
    ]
    if available_trainers:
        already_selected_ids = await _already_selected_trainer_ids(db, requirement)
        available_trainers = [
            trainer
            for trainer in available_trainers
            if _clean(trainer.get("trainer_id")) not in already_selected_ids
        ]
    scored = [
        scored_trainer
        for trainer in available_trainers
        if (scored_trainer := _score_trainer(trainer, requirement)) is not None
    ]
    if _requirement_date_tokens(requirement) or training_date_keys(requirement):
        scored = [
            trainer for trainer in scored
            if not await _trainer_has_date_conflict(db, _clean(trainer.get("trainer_id")), requirement)
        ]
    scored.sort(
        key=lambda trainer: (
            _safe_float(trainer.get("match_score"), 0)
            + (5.0 if trainer.get("trainer_priority") is True else 0.0),
            1 if trainer.get("trainer_priority") is True else 0,
            _safe_float(trainer.get("match_score"), 0),
            _safe_float(trainer.get("experience_years"), 0),
            1 if trainer.get("email") else 0,
        ),
        reverse=True,
    )

    # Present up to ten qualified trainers. When a client has supplied a
    # location, the first five are local and the next five are from other
    # locations, while retaining the normal scoring within each group.
    top_n = 10
    existing = existing or {}
    old_trainers = existing.get("top_trainers", []) or []
    old_by_id = {
        _clean(trainer.get("trainer_id")): trainer
        for trainer in old_trainers
        if trainer.get("trainer_id")
    }
    preferred_location = _clean(requirement.get("preferred_location") or requirement.get("location"))
    top_trainers = _location_balanced_trainers(scored, preferred_location, top_n)
    # Preserve an already-selected trainer even when the refreshed matching
    # pool no longer contains that profile.  Selection is a workflow state,
    # not something that should be lost during a ranking refresh.
    selected_id = _clean(requirement.get("selected_trainer_id"))
    selected_name = _clean(requirement.get("selected_trainer_name"))
    if selected_id and not any(_clean(t.get("trainer_id")) == selected_id for t in top_trainers):
        selected = next((t for t in all_trainers if _clean(t.get("trainer_id")) == selected_id), None)
        if not selected:
            selected = {
                "trainer_id": selected_id,
                "name": selected_name or "Selected trainer",
                "email": _clean(requirement.get("selected_trainer_email")),
                "pipeline_status": "selected",
            }
        selected = dict(selected)
        selected["selected"] = True
        selected["selection_status"] = "selected"
        selected["pipeline_status"] = "selected"
        top_trainers = [selected]
    new_ids = {_clean(trainer.get("trainer_id")) for trainer in top_trainers}
    for index, trainer in enumerate(top_trainers, start=1):
        trainer["rank"] = index
        old = old_by_id.get(_clean(trainer.get("trainer_id")))
        if old:
            trainer.update(_merge_pipeline_state(trainer, old))
        if _clean(trainer.get("pipeline_status")).lower() == "profile_review":
            trainer["pipeline_status"] = "shortlisted"
        else:
            trainer["pipeline_status"] = trainer.get("pipeline_status") or "shortlisted"
        # A generated Meet link and interview date are the authoritative
        # evidence that the interview was scheduled.  Ranking refreshes can
        # otherwise rehydrate an older slot_booked/sent_to_client state and
        # make the UI fall back to Details Received.
        if _clean(trainer.get("interview_link") or trainer.get("meet_link")) and _clean(trainer.get("interview_date")):
            trainer["pipeline_status"] = "interview_scheduled"
            trainer["interview_scheduled"] = True
            trainer["meet_link"] = trainer.get("meet_link") or trainer.get("interview_link")
            if _clean(trainer.get("slot_status")).lower() == "sent_to_client":
                trainer["slot_status"] = "interview_link_sent"

    # Do not retain previously shortlisted trainers when the ranking is
    # refreshed: the shortlist must contain only the current top candidate.

    now = datetime.utcnow()
    local_count = sum(1 for trainer in top_trainers if _is_same_location(trainer, preferred_location))
    other_count = len(top_trainers) - local_count
    warnings = [] if all_trainers else ["No trainers available in database."]
    if preferred_location and local_count < 5:
        warnings.append(f"Only {local_count} qualified trainer(s) are available in {preferred_location}.")
    if preferred_location and other_count < 5:
        warnings.append("Fewer than five qualified trainers are available outside the requested location.")
    doc = {
        "shortlist_id": existing.get("shortlist_id") or f"SL-{uuid.uuid4().hex[:8].upper()}",
        "requirement_id": req_id,
        "company_id": requirement.get("company_id", ""),
        "client_company": requirement.get("client_company", ""),
        "client_contact_name": requirement.get("client_contact_name") or requirement.get("client_name", ""),
        "client_contact_email": requirement.get("client_contact_email") or requirement.get("client_email", ""),
        "technology_needed": requirement.get("technology_needed", ""),
        "top_trainers": top_trainers,
        "total_matched": len(scored),
        "total_trainers_scanned": len(all_trainers),
        "total_available": len(available_trainers),
        "location_strategy": "five_local_five_other" if preferred_location else "top_ten_by_score",
        "requested_location": preferred_location,
        "local_trainer_count": local_count,
        "other_location_trainer_count": other_count,
        "category_filter_applied": False,
        "no_category_match": bool(requirement.get("technology_needed")) and len(scored) == 0,
        "category_match_count": len(scored),
        "pipeline_summary": {
            "pipeline_version": PIPELINE_VERSION,
            # Matching is only the first workflow phase.  Do not report the
            # end-to-end workflow as complete before the client handoff and
            # downstream selection/training stages have actually happened.
            "status": "in_progress",
            "matching_status": "completed",
            "current_stage": "contacting_trainers",
            "client_handoff_completed": bool(
                (existing.get("pipeline_summary") or {}).get("client_handoff_completed")
                or any(t.get("client_slots_sent") or t.get("slot_status") in {"sent_to_client", "confirmed_by_client"} for t in top_trainers)
            ),
            "total_candidates": len(available_trainers),
            "ranked_count": len(scored),
            "top_count": len(top_trainers),
            "warnings": warnings,
            "errors": [],
        },
        "pipeline_stage_log": [
            {
                "stage": "trainer_db_sync",
                "status": "completed",
                "detail": {
                    "total_trainers_scanned": len(all_trainers),
                    "available_trainers": len(available_trainers),
                    "ranked_count": len(scored),
                    "top_count": len(top_trainers),
                    "local_trainer_count": local_count,
                    "other_location_trainer_count": other_count,
                },
                "at": now.isoformat(),
            }
        ],
        "matching_pipeline_version": PIPELINE_VERSION,
        "pipeline_warnings": warnings,
        "pipeline_errors": [],
        "auto_created": True,
        "updated_at": now,
        "created_at": existing.get("created_at") or now,
    }
    set_doc = {k: v for k, v in doc.items() if k not in {"shortlist_id", "created_at"}}
    await db["shortlists"].update_one(
        {"requirement_id": req_id},
        {
            "$set": set_doc,
            "$setOnInsert": {
                "shortlist_id": doc["shortlist_id"],
                "created_at": doc["created_at"],
            },
        },
        upsert=True,
    )
    await update_requirement_finance_status(req_id, {
            "total_matched": len(scored),
            "top_count": len(top_trainers),
    })
    return doc


def _workflow_summary(doc: Dict[str, Any]) -> Dict[str, Any]:
    trainers = doc.get("top_trainers", []) or []
    stages = {
        _clean(trainer.get("pipeline_status") or trainer.get("status")).lower()
        for trainer in trainers
    }
    mail_types = {
        _clean(trainer.get("last_mail_type") or trainer.get("last_mail_type_attempted")).lower()
        for trainer in trainers
    }
    delivered = [
        trainer for trainer in trainers
        if trainer.get("client_slots_sent") is True
        and _clean(trainer.get("client_slots_email_id"))
        and _clean(trainer.get("slot_status")).lower() in {"sent_to_client", "confirmed_by_client", "selected_by_client", "interview_link_sent", "client_interview_send_failed"}
    ]
    handoff_retry_pending = [
        trainer for trainer in trainers
        if not trainer.get("client_slots_sent")
        and _clean(trainer.get("slot_status")).lower() in {
            "client_handoff_retry_pending",
            "client_slot_send_failed",
        }
    ]
    if "training_confirmed" in stages:
        status, current_stage = "completed", "training_confirmed"
    elif "selected" in stages or any(
        t.get("selected") is True or t.get("selection_status") == "selected"
        for t in trainers
    ):
        status, current_stage = "in_progress", "trainer_selected"
    elif any(
        _clean(trainer.get("pipeline_status") or trainer.get("status")).lower()
        in {"interview_scheduled", "interview_completed"}
        and trainer in delivered
        for trainer in trainers
    ):
        status, current_stage = "in_progress", "interview_link_sent"
    elif delivered:
        status, current_stage = "in_progress", "client_handoff_sent"
    elif any(t.get("slot_status") == "pending_approval" for t in trainers):
        status, current_stage = "in_progress", "client_handoff_pending_approval"
    elif any(t.get("slot_status") == "client_handoff_needs_input" for t in trainers):
        status, current_stage = "needs_input", "client_handoff_needs_input"
    elif handoff_retry_pending:
        status, current_stage = "in_progress", "client_handoff_retry_pending"
    elif stages & {"slot_booked", "waiting_reply3"} or mail_types & {"mail3", "mail3_slot_booking"}:
        status, current_stage = "in_progress", "awaiting_trainer_slots"
    elif stages & {"details_received", "waiting_reply2", "mail1_replied"}:
        status, current_stage = "in_progress", "collecting_trainer_details"
    else:
        status, current_stage = "in_progress", "contacting_trainers"
    return {
        **(doc.get("pipeline_summary") or {}),
        "status": status,
        "matching_status": "completed",
        "current_stage": current_stage,
        "client_handoff_completed": bool(delivered),
        "client_handoff_count": len(delivered),
        "client_handoff_retry_pending": bool(handoff_retry_pending),
    }


def _shortlist_response(doc: Dict[str, Any]) -> Dict[str, Any]:
    trainers = doc.get("top_trainers", []) or []
    response_doc = {**doc, "pipeline_summary": _workflow_summary(doc)}
    return {
        "success": True,
        **response_doc,
        "shortlist": response_doc,
        "top_trainers": trainers,
        "trainers": trainers,
    }


def _thread_log_response(log: Dict[str, Any]) -> Dict[str, Any]:
    item = dict(log)
    if item.get("direction") == "outbound":
        item["direction"] = "sent"
    elif item.get("direction") == "inbound":
        item["direction"] = "received"
    if not item.get("body") and item.get("body_snippet"):
        item["body"] = item.get("body_snippet")
    return item


def _log_text_for_thread(log: Dict[str, Any]) -> str:
    return "\n".join(
        _clean(log.get(key))
        for key in ("subject", "body", "body_snippet", "raw_body", "clean_body")
        if log.get(key)
    )


def _log_matches_trainer_thread(log: Dict[str, Any], trainer_id: str, trainer_name: str) -> bool:
    if trainer_id and _clean(log.get("trainer_id")) == trainer_id:
        return True
    text = _log_text_for_thread(log)
    if trainer_id and re.search(rf"\bRef\s*:\s*REQ-[A-Z0-9-]+\s*/\s*{re.escape(trainer_id)}\b", text, flags=re.IGNORECASE):
        return True
    if trainer_name and re.search(rf"\bDear\s+{re.escape(trainer_name)}\b", text, flags=re.IGNORECASE):
        return True
    return False


@router.get("/thread")
async def get_shortlist_thread(
    requirement_id: str = Query(...),
    trainer_id: str = Query(""),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    trainer_email = ""
    trainer_name = ""
    if trainer_id:
        shortlist = await db["shortlists"].find_one(
            {"requirement_id": requirement_id},
            {"_id": 0, "top_trainers": 1},
        ) or {}
        for trainer in shortlist.get("top_trainers") or []:
            if str(trainer.get("trainer_id") or "") == str(trainer_id):
                trainer_email = _clean(trainer.get("email") or trainer.get("trainer_email"))
                trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name"))
                break

    logs = sorted(
        await get_requirement_email_timeline(requirement_id, limit=500),
        key=lambda item: str(item.get("created_at") or item.get("sent_at") or ""),
        reverse=True,
    )
    if trainer_id:
        email_logs: List[Dict[str, Any]] = []
        if trainer_email:
            email_logs = await get_trainer_email_timeline(trainer_email, limit=200)
        specific_logs = [
            log for log in logs
            if _log_matches_trainer_thread(log, trainer_id, trainer_name)
        ]
        if specific_logs:
            seen_keys = set()
            merged_logs = []
            for log in [*specific_logs, *email_logs]:
                key = (
                    _clean(log.get("email_id"))
                    or _clean(log.get("gmail_message_id"))
                    or _clean(log.get("message_id_header"))
                    or f"{_clean(log.get('direction'))}:{_clean(log.get('subject'))}:{_clean(log.get('created_at'))}"
                )
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                merged_logs.append(log)
            logs = merged_logs
        elif email_logs:
            logs = email_logs
    messages = []
    for log in logs:
        item = _thread_log_response(log)
        if trainer_id and not item.get("trainer_id") and trainer_email and _log_matches_trainer_thread(log, trainer_id, trainer_name):
            sender = _clean(item.get("from_email") or item.get("sender") or item.get("sender_email")).lower()
            recipient = _clean(item.get("recipient") or item.get("to_email")).lower()
            if sender == trainer_email.lower() or recipient == trainer_email.lower():
                item["trainer_id"] = trainer_id
                item["trainer_name"] = item.get("trainer_name") or trainer_name
        if requirement_id and not item.get("requirement_id"):
            item["requirement_id"] = requirement_id
        messages.append(item)
    return {"success": True, "requirement_id": requirement_id, "thread": messages, "messages": messages}


@router.get("/thread-states")
async def get_thread_states(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Return pipeline stage counts across all active shortlists."""
    pipeline = [
        {"$unwind": "$top_trainers"},
        {"$group": {"_id": "$top_trainers.pipeline_status", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    stages = {r["_id"]: r["count"] async for r in db["shortlists"].aggregate(pipeline) if r["_id"]}
    return {"success": True, "stage_counts": stages}


INTERVIEW_DOWNSTREAM_STAGES = {
    "interview_completed", "selected", "rejected", "stopped_selected", "toc_requested", "toc_received_pending",
    "training_confirmed", "po_requested", "client_po_received", "invoice_generated", "invoice_sent",
}


def _apply_interview_schedule(trainer: Dict[str, Any], schedule: Dict[str, Any]) -> bool:
    """Bring the shortlist stage up to date from a persisted scheduled meeting."""
    stage = _clean(trainer.get("pipeline_status") or trainer.get("status")).lower()
    date = schedule.get("interview_date") or schedule.get("date_time_text") or schedule.get("interview_at")
    link = _clean(schedule.get("interview_link") or schedule.get("meet_link"))
    changed = False
    updates = {
        "interview_scheduled": True,
        "interview_date": date,
        "interview_link": link,
        "meet_link": link,
        "interview_scheduled_at": schedule.get("updated_at") or schedule.get("created_at"),
    }
    if _clean(schedule.get("meet_bot_status")).lower() == "completed":
        updates["interview_completed"] = True
        updates["interview_completed_at"] = schedule.get("meet_bot_left_at") or schedule.get("meet_bot_updated_at")
    for key, value in updates.items():
        if value is not None and trainer.get(key) != value:
            trainer[key] = value
            changed = True
    if updates.get("interview_completed") and stage not in INTERVIEW_DOWNSTREAM_STAGES:
        trainer["pipeline_status"] = "interview_completed"
        changed = True
    elif stage not in INTERVIEW_DOWNSTREAM_STAGES:
        if stage != "interview_scheduled":
            trainer["pipeline_status"] = "interview_scheduled"
            changed = True
        if _clean(trainer.get("slot_status")).lower() != "interview_link_sent":
            trainer["slot_status"] = "interview_link_sent"
            changed = True
    return changed


async def _sync_scheduled_interviews(db: AsyncIOMotorDatabase, requirement_id: str, doc: Dict[str, Any]) -> Dict[str, Any]:
    trainers = doc.get("top_trainers") or []
    if not trainers:
        return doc

    schedules = [
        schedule for schedule in await get_requirement_email_timeline(requirement_id)
        if schedule.get("interview_scheduled") is True
    ]
    schedules.sort(key=lambda item: str(item.get("updated_at") or item.get("created_at") or ""), reverse=True)
    if not schedules:
        return doc

    changed = False
    interview_completed_at = None
    for trainer in trainers:
        trainer_id = _clean(trainer.get("trainer_id"))
        trainer_email = _clean(trainer.get("email") or trainer.get("trainer_email")).lower()
        schedule = next((item for item in schedules if trainer_id and _clean(item.get("trainer_id")) == trainer_id), None)
        if schedule is None and trainer_email:
            schedule = next((
                item for item in schedules
                if trainer_email in {
                    _clean(item.get("trainer_email")).lower(),
                    _clean(item.get("to_email") or item.get("recipient")).lower(),
                }
            ), None)
        if schedule:
            changed = _apply_interview_schedule(trainer, schedule) or changed
            if _clean(schedule.get("meet_bot_status")).lower() == "completed":
                interview_completed_at = schedule.get("meet_bot_left_at") or schedule.get("meet_bot_updated_at")

    if interview_completed_at:
        doc["interview_status"] = "completed"
        doc["interview_completed_at"] = interview_completed_at
        await update_requirement_finance_status(requirement_id, {
            "interview_status": "completed", "interview_completed_at": interview_completed_at,
        })

    if changed:
        doc["updated_at"] = datetime.utcnow()
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id},
            {"$set": {"top_trainers": trainers, "updated_at": doc["updated_at"]}},
        )
    return doc


@router.get("/{requirement_id}")
async def get_shortlist(requirement_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    doc = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0})
    email_timeline = await get_requirement_email_timeline(requirement_id, limit=500)
    requirement = await _load_requirement_from_owner(requirement_id, db)
    # Reading a shortlist happens on page load and during live status polling.
    # Re-ranking the entire trainer directory here makes every read expensive
    # and duplicates the explicit refresh-shortlist operation. Only build a
    # shortlist on read when one does not exist yet; existing shortlists are
    # refreshed through the dedicated POST refresh route.
    if requirement and not doc:
        doc = await _sync_shortlist_with_trainers(db, requirement, doc)
    elif not doc:
        now = datetime.utcnow()
        doc = {
            "shortlist_id": f"SL-{uuid.uuid4().hex[:8].upper()}",
            "requirement_id": requirement_id,
            "technology_needed": "",
            "top_trainers": [],
            "total_matched": 0,
            "total_trainers_scanned": 0,
            "total_available": 0,
            "category_filter_applied": False,
            "no_category_match": False,
            "category_match_count": 0,
            "pipeline_summary": {
                "pipeline_version": PIPELINE_VERSION,
                "status": "missing_requirement",
                "total_candidates": 0,
                "ranked_count": 0,
                "top_count": 0,
                "warnings": ["Requirement not found for this shortlist id."],
                "errors": [],
            },
            "pipeline_warnings": ["Requirement not found for this shortlist id."],
            "pipeline_errors": [],
            "auto_created": False,
            "missing_requirement": True,
            "created_at": now,
            "updated_at": now,
        }
    doc = await _sync_scheduled_interviews(db, requirement_id, doc)
    top_trainers = doc.get("top_trainers") or []
    changed = False
    for trainer in top_trainers:
        stage = _clean(trainer.get("pipeline_status") or trainer.get("last_mail_type")).lower()
        trainer_id = _clean(trainer.get("trainer_id"))
        trainer_email = _clean(trainer.get("email") or trainer.get("trainer_email"))
        waiting_for_mail1_reply = stage in {"waiting_reply1", "mail1", "mail1_sent", "mail1_reminder"}
        if waiting_for_mail1_reply:
            if trainer_id or trainer_email:
                inbound_candidates = [
                    item for item in email_timeline
                    if item.get("direction") in {"inbound", "received"}
                    and item.get("source_outbound_mail_type") in {"mail1", "mail1_reminder"}
                    and (
                        _clean(item.get("trainer_id")) == trainer_id if trainer_id else
                        trainer_email.lower() in {
                            _clean(item.get("from_email")).lower(), _clean(item.get("sender")).lower(),
                            _clean(item.get("sender_email")).lower(),
                        }
                    )
                ]
                inbound_reply = max(
                    inbound_candidates,
                    key=lambda item: str(item.get("created_at") or item.get("received_at") or ""),
                    default=None,
                )
                if inbound_reply:
                    reply_category = _clean(
                        inbound_reply.get("office_mail_category") or inbound_reply.get("scenario")
                    ).lower()
                    reply_reason = _clean(inbound_reply.get("classification_reason")).lower()
                    if (
                        reply_category in {"trainer_general_question", "trainer_content_doubt", "trainer_logistics_query"}
                        or reply_reason.startswith("trainer_question_")
                    ):
                        # Trainer questions are a separate side-flow. They must
                        # remain visible in email history without moving the
                        # Shortlist1 pipeline away from its existing stage.
                        continue
                    positive_reply = _is_positive_reply_doc(inbound_reply)
                    mail2_sent = any(
                        item.get("mail_type") in {"mail2", "mail2_followup"} and item.get("status") == "sent"
                        and (_clean(item.get("trainer_id")) == trainer_id if trainer_id else
                             _clean(item.get("recipient")).lower() == trainer_email.lower())
                        for item in email_timeline
                    )
                    trainer["pipeline_status"] = "waiting_reply2" if mail2_sent else ("mail1_replied" if positive_reply else "mail1_question")
                    trainer["mail1_replied_at"] = inbound_reply.get("received_at") or inbound_reply.get("created_at")
                    trainer["last_reply_snippet"] = _clean(inbound_reply.get("body_snippet") or inbound_reply.get("body"))[:500]
                    trainer["reply_sentiment"] = "positive" if positive_reply else "needs_review"
                    changed = True
                    continue

        if stage not in {"waiting_reply1", "mail1", "mail1_sent", "mail1_reminder"}:
            continue

        sent_log = any(
            item.get("mail_type") in {"mail1", "mail1_reminder"} and item.get("status") == "sent"
            and (_clean(item.get("trainer_id")) == trainer_id if trainer_id else
                 _clean(item.get("recipient")).lower() == trainer_email.lower())
            for item in email_timeline
        )
        if sent_log and not _clean(trainer.get("last_mail_error")):
            continue

        trainer["pipeline_status"] = "shortlisted"
        trainer.pop("last_mail_type", None)
        trainer["last_mail_error"] = trainer.get("last_mail_error") or "Mail 1 was not delivered"
        changed = True

    if changed:
        doc["top_trainers"] = top_trainers
        doc["updated_at"] = datetime.utcnow()
        await db["shortlists"].update_one(
            {"requirement_id": requirement_id},
            {"$set": {"top_trainers": top_trainers, "updated_at": doc["updated_at"]}},
        )

    return _shortlist_response(doc)


@router.post("/generate-ai-mail")
async def generate_ai_mail(payload: GenerateAiMailRequest, db: AsyncIOMotorDatabase = Depends(get_db)):
    """Draft Shortlist or Shortlist 1 email text with the LLM when AI generation is on."""
    if await get_generation_mode() != "ai":
        raise HTTPException(409, "AI generation is off. Enable AI text generation first.")
    requirement = await get_requirement(payload.requirement_id)
    domain = _clean(
        requirement.get("technology_needed")
        or requirement.get("domain")
        or requirement.get("title")
        or "Training"
    )
    trainer_name = _clean(payload.trainer_name) or "Trainer"
    mail_type = _clean(payload.mail_type) or "mail1"
    fallback_subject = _clean(payload.subject) or f"Training Opportunity - {domain}"
    fallback_body = _clean(payload.body)
    if mail_type in {"mail1", "first"}:
        trainer = {}
        if payload.trainer_id:
            shortlist = await db["shortlists"].find_one({"requirement_id": payload.requirement_id}, {"_id": 0}) or {}
            trainer = next(
                (item for item in shortlist.get("top_trainers") or [] if str(item.get("trainer_id") or "") == str(payload.trainer_id)),
                {},
            )
        draft = await _ai_trainer_mail1(
            db,
            trainer_name=trainer_name,
            domain=domain,
            requirement={**requirement, **{key: trainer[key] for key in ("clahan_offer_per_day", "clahan_skill_tier") if trainer.get(key) is not None}},
            fallback_subject=fallback_subject,
            fallback_body=fallback_body or _clean_confirmed_mail1_body(trainer_name, requirement, domain, trainer),
        )
    else:
        draft = await _ai_stage_mail(
            trainer_name=trainer_name,
            domain=domain,
            mail_type=mail_type,
            fallback_subject=fallback_subject,
            fallback_body=fallback_body,
            batch_rules=_all_mail_batch_rules(requirement),
        )
    if not draft or not _clean(draft.get("body")):
        raise HTTPException(502, "AI email generation failed. No template was substituted. Retry or select Template mode explicitly.")
    return {
        "success": True,
        "generation_mode": "ai",
        "mail_type": mail_type,
        "subject": draft["subject"],
        "body": draft["body"],
    }


@router.post("/send-mail")
async def send_shortlist_mail(
    payload: SendMailRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Send the configured mail_type email to one or all trainers on a shortlist."""
    shortlist = await db["shortlists"].find_one({"requirement_id": payload.requirement_id}, {"_id": 0}) or {}
    requirement = await get_requirement(payload.requirement_id)
    if not requirement:
        requirement = await _load_requirement_from_owner(payload.requirement_id, db) or {}
    if requirement:
        shortlist = await _sync_shortlist_with_trainers(db, requirement, shortlist)
    elif not shortlist:
        raise HTTPException(404, "Shortlist not found")
    email_timeline = await get_requirement_email_timeline(payload.requirement_id, limit=500)

    top_trainers: List[Dict[str, Any]] = shortlist.get("top_trainers") or []

    if payload.to_email:
        matched = next(
            (t for t in top_trainers if str(t.get("trainer_id") or "") == str(payload.trainer_id or "")),
            {},
        )
        targets = [{
            "trainer_id": payload.trainer_id or "",
            "email": payload.to_email,
            "name": payload.to_name or payload.trainer_name or matched.get("name") or matched.get("trainer_name") or "Trainer",
        }]
    elif payload.trainer_ids:
        targets = [t for t in top_trainers if t.get("trainer_id") in payload.trainer_ids]
    else:
        targets = [t for t in top_trainers if t.get("pipeline_status") not in ("stopped_selected", "declined")]

    mail_type = _clean(payload.mail_type).lower()
    if mail_type in {"trainer_acknowledgment", "trainer_ack", "trainer_rate_accepted"}:
        raise HTTPException(
            400,
            "Trainer thank-you acknowledgements are disabled. Send Mail 3 slot booking or a missing-details request instead.",
        )
    if mail_type == "mail2":
        raise HTTPException(
            400,
            "Generic Mail 2 is disabled. Mail 1 collects profile, availability and exactly three slots; only mail2_followup may request a genuinely missing item once.",
        )
    if mail_type in {
        "mail3", "mail3_slot_booking", "mail3_slot_followup",
        "mail3_too_many", "mail3_too_many_slots", "mail3_too_few", "mail3_too_few_slots",
    }:
        raise HTTPException(
            400,
            "Mail 3 slot templates are retired. Mail 1 requests exactly three slots; after a valid reply, use the client handoff instead.",
        )
    if mail_type in {"mail6", "mail6_toc", "toc-request"}:
        raise HTTPException(
            400,
            "A separate ToC request is retired. The client or generated ToC is attached in Mail 1 for trainer delivery review.",
        )
    if mail_type in {"commercial_negotiation", "trainer_rate_discussion", "trainer_rate_rejected"}:
        raise HTTPException(
            400,
            "Trainer commercial-request templates are retired. Client commercial is the source of truth and trainer allocation is calculated by Clahan.",
        )
    if (
        not _clean(payload.body)
        and mail_type not in {"mail1", "first", "mail2_followup"}
        and mail_type not in CLIENT_COMMERCIAL_MAIL_TYPES
    ):
        # Do not let an empty request select an old email-service template.
        # The live workflow creates its one permitted Mail 2 follow-up in the
        # reply processor, where it knows the exact missing item.  Other
        # manual stages must supply their reviewed message explicitly.
        raise HTTPException(
            409,
            "Automatic template generation is retired for this stage. Use the current reply workflow, or provide a reviewed manual message.",
        )
    elif mail_type in DETAIL_FOLLOWUP_TYPES and not payload.to_email:
        targets = [
            t for t in targets
            if _clean(t.get("pipeline_status")).lower() in {"mail1_replied", "waiting_reply2", "details_received"}
            or _clean(t.get("reply_sentiment")).lower() == "positive"
        ]
        # The shortlist poll stores only a short preview for display. A valid
        # third slot often appears after the first 300 characters, so use the
        # complete inbound Mail 1 body when deciding whether a follow-up is
        # actually needed.
        full_reply_targets = []
        for trainer in targets:
            trainer_id = _clean(trainer.get("trainer_id"))
            trainer_email = _clean(trainer.get("email") or trainer.get("trainer_email"))
            if not trainer_id and not trainer_email:
                full_reply_targets.append(trainer)
                continue
            latest_reply = max(
                (
                    item for item in email_timeline
                    if item.get("direction") in {"inbound", "received"}
                    and item.get("source_outbound_mail_type") in {"mail1", "mail1_reminder"}
                    and (_clean(item.get("trainer_id")) == trainer_id if trainer_id else
                         trainer_email.lower() in {_clean(item.get("from_email")).lower(), _clean(item.get("sender")).lower(), _clean(item.get("sender_email")).lower()})
                ),
                key=lambda item: str(item.get("created_at") or item.get("received_at") or ""),
                default=None,
            )
            full_body = _clean(
                (latest_reply or {}).get("clean_body")
                or (latest_reply or {}).get("raw_body")
                or (latest_reply or {}).get("body")
                or (latest_reply or {}).get("reply_text")
                or (latest_reply or {}).get("body_snippet")
            )
            if full_body:
                trainer = {**trainer, "mail1_reply_text": full_body}
            full_reply_targets.append(trainer)
        targets = full_reply_targets
        # Never ask again unless the analysed record has a specific missing
        # item requested by the client.
        targets = [t for t in targets if _trainer_missing_followup_details(t, requirement)]
    elif mail_type in CLIENT_COMMERCIAL_MAIL_TYPES and not payload.to_email:
        commercial_targets = []
        for t in targets:
            amounts = _trainer_commercial_amounts(t)
            if not amounts:
                continue
            enriched = dict(t)
            enriched["_commercial_amounts"] = amounts
            enriched["_lowest_commercial_amount"] = min(amounts)
            commercial_targets.append(enriched)
        targets = sorted(commercial_targets, key=lambda item: item.get("_lowest_commercial_amount", 0))

    if not targets:
        if mail_type == "mail2":
            return {"success": True, "sent": 0, "message": "No positive Mail 1 trainer replies found for slot booking"}
        if mail_type in DETAIL_FOLLOWUP_TYPES:
            return {"success": True, "sent": 0, "message": "No trainer has a client-requested missing detail to follow up"}
        if mail_type in CLIENT_COMMERCIAL_MAIL_TYPES:
            return {"success": True, "sent": 0, "message": "No trainers with commercial amounts found for client commercial mail"}
        return {"success": True, "sent": 0, "message": "No eligible trainers found"}

    results = []
    attempted_recipients = set()
    quota_blocked = False
    ai_wording = await get_generation_mode() == "ai"
    for t in targets:
        auto_toc_sent = False
        trainer_email = t.get("email") or t.get("trainer_email") or ""
        trainer_name = payload.to_name or t.get("name") or t.get("trainer_name") or "Trainer"
        if payload.to_email:
            trainer_email = payload.to_email
            trainer_name = payload.to_name or trainer_name
        elif mail_type in CLIENT_COMMERCIAL_MAIL_TYPES:
            trainer_email = _client_email_from_requirement(requirement, shortlist)
        if not trainer_email:
            reason = "skipped_no_client_email" if mail_type in CLIENT_COMMERCIAL_MAIL_TYPES else "skipped_no_email"
            results.append({"trainer_id": t.get("trainer_id"), "status": reason})
            continue
        if quota_blocked:
            results.append({
                "trainer_id": t.get("trainer_id"),
                "email": trainer_email,
                "status": "skipped_quota_blocked",
                "error_message": "Gmail sending quota exceeded; remaining sends were not attempted.",
            })
            continue
        recipient_key = trainer_email.strip().lower()
        if recipient_key in attempted_recipients:
            results.append({
                "trainer_id": t.get("trainer_id"),
                "email": trainer_email,
                "status": "skipped_duplicate_recipient",
            })
            continue

        trainer_id = _clean(t.get("trainer_id") or payload.trainer_id)
        missing_followup_details = _trainer_missing_followup_details(t, requirement) if mail_type in DETAIL_FOLLOWUP_TYPES else []
        if mail_type in DETAIL_FOLLOWUP_TYPES and not missing_followup_details:
            results.append({
                "trainer_id": trainer_id,
                "email": trainer_email,
                "status": "skipped_details_already_available",
            })
            continue
        if mail_type in DETAIL_FOLLOWUP_TYPES:
            # A missing item may remain unresolved for some time, but that is
            # never permission to resend the same Mail 2 on every automation
            # pass.  A human can deliberately use the separate follow-up
            # action after reviewing the outstanding detail.
            existing_followup = next((
                item for item in email_timeline
                if item.get("direction") == "outbound" and item.get("status") == "sent"
                and item.get("mail_type") == payload.mail_type
                and (_clean(item.get("trainer_id")) == trainer_id if trainer_id else
                     _clean(item.get("recipient")).lower() == trainer_email.lower())
            ), None)
            if existing_followup:
                results.append({
                    "trainer_id": trainer_id,
                    "email": trainer_email,
                    "status": "skipped_already_sent",
                    "email_id": existing_followup.get("email_id", ""),
                    "sent_at": existing_followup.get("sent_at"),
                })
                continue
        if mail_type in {"mail1", "first"}:
            existing_mail1 = next((
                item for item in email_timeline
                if item.get("direction") == "outbound" and item.get("status") == "sent"
                and item.get("mail_type") in {"mail1", "first"}
                and (_clean(item.get("trainer_id")) == trainer_id if trainer_id else
                     _clean(item.get("recipient")).lower() == trainer_email.lower())
            ), None)
            if existing_mail1:
                already_sent_at = existing_mail1.get("sent_at") or datetime.now(timezone.utc)
                await db["shortlists"].update_one(
                    {"requirement_id": payload.requirement_id, "top_trainers.trainer_id": trainer_id},
                    {"$set": {
                        "top_trainers.$.pipeline_status": "waiting_reply1",
                        "top_trainers.$.last_mail_type": "mail1",
                        "top_trainers.$.last_mailed_at": already_sent_at,
                        "top_trainers.$.last_mail_error": "",
                        "top_trainers.$.mail1_email_id": existing_mail1.get("email_id", ""),
                        "top_trainers.$.mail1_sent_at": already_sent_at,
                    }},
                )
                results.append({
                    "trainer_id": trainer_id,
                    "email": trainer_email,
                    "status": "skipped_already_sent",
                    "email_id": existing_mail1.get("email_id", ""),
                    "sent_at": already_sent_at,
                })
                continue

        attempted_recipients.add(recipient_key)

        guarded_mail_type = (payload.mail_type or "").strip()
        trainer_selected = bool(t.get("selected") or t.get("selection_status") == "selected")
        if guarded_mail_type in {"mail5", "mail5_ok", "mail5_selection"}:
            results.append({
                "trainer_id": trainer_id,
                "email": trainer_email,
                "status": "skipped_template_removed",
                "error": "Trainer selection/onboarding email template has been removed.",
            })
            continue
        if guarded_mail_type in {"mail7", "mail7_confirm", "training_confirmation"}:
            if not trainer_selected:
                results.append({
                    "trainer_id": trainer_id,
                    "email": trainer_email,
                    "status": "skipped_not_selected_by_client",
                    "error": "Mail 7 confirmation can be sent only after explicit client selection.",
                })
                continue

        error_message = ""
        sent_email_id = ""
        delivery_pending = False
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                domain = _clean(
                    requirement.get("technology_needed")
                    or requirement.get("domain")
                    or shortlist.get("technology_needed")
                    or "Training"
                )
                duration = _clean_duration_text(
                    requirement.get("duration_text")
                    or (f"{requirement.get('duration_days')} day(s)" if requirement.get("duration_days") else "")
                    or (f"{requirement.get('duration_hours')} hour(s)" if requirement.get("duration_hours") else "")
                )
                dates = _clean(
                    requirement.get("training_dates")
                    or requirement.get("preferred_dates")
                    or requirement.get("dates")
                    or requirement.get("date_time_text")
                    or requirement.get("timeline")
                    or requirement.get("schedule")
                    or requirement.get("training_schedule")
                    or requirement.get("timing")
                    or requirement.get("session_timing")
                    or " to ".join(part for part in [requirement.get("timeline_start"), requirement.get("timeline_end")] if part)
                )
                if not dates:
                    raw_requirement_text = _client_requirement_text(requirement)
                    date_match = re.search(
                        r"(?im)^\s*(?:training\s*)?(?:dates?|schedule|timings?)\s*[:\-]\s*(.+)$",
                        raw_requirement_text or "",
                    )
                    if date_match:
                        dates = _clean(date_match.group(1))
                location = _clean(requirement.get("preferred_location") or requirement.get("location"))
                # Keep the Mail 1 route on the same proposal detector as the
                # client handoff.  Do not fall back to the confirmed template
                # merely because an older requirement lacks batch_flow.
                is_proposal_flow = _is_proposal_requirement(requirement)
                subject = payload.subject or f"Training Opportunity - {domain}"
                body = payload.body or (
                    f"Dear {trainer_name},\n\n"
                    "We have a training requirement matching your profile. Please revert if interested.\n\n"
                    f"Regards,\nClahan Technologies\n{getattr(settings, 'FROM_EMAIL', None) or 'sujithaofficial585@gmail.com'}"
                )
                if not payload.body and mail_type in CLIENT_COMMERCIAL_MAIL_TYPES:
                    commercial_message = _client_commercial_message(
                        requirement,
                        shortlist,
                        t,
                        t.get("_commercial_amounts") or _trainer_commercial_amounts(t),
                    )
                    subject = payload.subject or commercial_message["subject"]
                    body = commercial_message["body"]
                if mail_type in ("mail1", "first"):
                    # Mail 1 now starts from the analysed requirement, never
                    # from an old frontend preview. If AI wording is enabled
                    # below it receives this verified body only as its
                    # fact-preserving fallback.
                    body = _clean_confirmed_mail1_body(trainer_name, requirement, domain, t)
                elif mail_type in DETAIL_FOLLOWUP_TYPES:
                    # Mail 2 is never a broad template. The calculated list
                    # contains only the still-missing client-requested detail.
                    subject = f"Training Requirement - {domain} | Additional Details Required"
                    body = _trainer_mail2_followup_body(
                        trainer_name,
                        requirement,
                        domain,
                        missing_followup_details,
                    )
                ai_mail1_used = False
                # The automatic pipeline can pass a preview/template body in
                # its payload.  In AI mode that body is the grounded fallback,
                # not a reason to skip AI generation.
                if mail_type in ("mail1", "first"):
                    # The same Clahan-selected offer grounds both deterministic
                    # and AI wording, including trainer-specific skill tiers.
                    ai_requirement = dict(requirement)
                    for offer_key in ("clahan_offer_per_day", "clahan_skill_tier"):
                        if t.get(offer_key) is not None:
                            ai_requirement[offer_key] = t[offer_key]
                    ai_mail1 = await _ai_trainer_mail1(
                        db,
                        trainer_name=trainer_name,
                        domain=domain,
                        requirement=ai_requirement,
                        fallback_subject=subject,
                        fallback_body=body,
                    )
                    if ai_mail1:
                        subject = ai_mail1["subject"]
                        body = ai_mail1["body"]
                        ai_mail1_used = True
                if payload.mail_type in ("mail1", "first") and not ai_mail1_used:
                    # Always build Mail 1 from the analysed trainer record so
                    # it cannot request profile, experience, or commercials
                    # which are already stored in the platform.
                    body = _clean_confirmed_mail1_body(trainer_name, requirement, domain, t)
                if payload.mail_type in ("mail1", "first"):
                    body = _ensure_trainer_mail1_commercial_section(body, requirement, t)
                    body = _append_missing_offer_confirmation(body, requirement, t)
                    body = _ensure_mail1_slot_examples(body)
                    missing_documents = [label for label in requested_documents(requirement) if label.lower() not in body.lower()]
                    if missing_documents:
                        body = _insert_before_signature(body, "Please also attach your " + " and ".join(missing_documents) + ".")
                send_payload = {
                    "to": trainer_email,
                    "subject": subject,
                    "body": body,
                    "mail_type": payload.mail_type,
                    "trainer_id": t.get("trainer_id"),
                    "trainer_name": trainer_name,
                    "requirement_id": payload.requirement_id,
                    "smtp_config": payload.smtp_config,
                }
                if payload.mail_type in ("mail1", "first"):
                    scope_attachments = _trainer_scope_attachments(requirement)
                    toc_action = _clean(
                        requirement.get("toc_action")
                        or (requirement.get("extracted") or {}).get("toc_action")
                    ).lower()
                    # A generated ToC needs a client-confirmed duration. A
                    # client-supplied agenda can still be sent as provided.
                    requires_toc = True
                    duration_confirmed = _confirmed_training_duration_days(requirement) is not None
                    if _has_client_supplied_toc(requirement):
                        if "approved toc/course agenda is attached" not in body.lower():
                            body = _insert_before_signature(
                                body,
                                "The approved ToC/course agenda is attached. Please use this scope when "
                                "confirming availability and delivery feasibility.",
                            )
                            send_payload["body"] = body
                    elif requires_toc:
                        # A proposed scope can only be generated after the client
                        # has stated its duration. Do not send a guessed agenda.
                        generated_toc = await _build_toc(requirement, t, db)
                        if generated_toc:
                            try:
                                # A saved or generated ToC can fail deterministic quality
                                # validation (for example, missing client-requested scope).
                                # Regenerate it automatically with the validator's feedback,
                                # then re-check it before attempting export or delivery.
                                max_toc_regenerations = 2
                                for regeneration in range(max_toc_regenerations + 1):
                                    generated_quality = generated_toc.get("quality") or {}
                                    if _clean(generated_quality.get("status")).lower() != "requires_regeneration":
                                        break
                                    issues = (
                                        generated_quality.get("validation_errors")
                                        or generated_quality.get("missing_requested_topics")
                                        or (generated_quality.get("content_evaluation") or {}).get("blocking_issues")
                                        or ["The ToC did not pass curriculum quality validation."]
                                    )
                                    if isinstance(issues, str):
                                        issues = [issues]
                                    if regeneration >= max_toc_regenerations:
                                        raise RuntimeError(
                                            "Mail 1 was not sent because automatic ToC regeneration failed "
                                            f"quality review after {max_toc_regenerations} retries: "
                                            + "; ".join(str(issue) for issue in issues)[:300]
                                        )
                                    logger.warning(
                                        "Regenerating ToC for Mail 1 to %s after quality failure %s/%s: %s",
                                        trainer_email, regeneration + 1, max_toc_regenerations,
                                        "; ".join(str(issue) for issue in issues)[:300],
                                    )
                                    regeneration_requirement = {
                                        **requirement,
                                        "_force_toc_regeneration": True,
                                        "_toc_regeneration_feedback": issues,
                                    }
                                    generated_toc = await _build_toc(regeneration_requirement, t, db)
                                    if not generated_toc:
                                        raise RuntimeError(
                                            "Mail 1 was not sent because automatic ToC regeneration returned no curriculum"
                                        )
                                toc_is_review_draft = False
                                toc_url = f"{DOC_SVC}/api/v1/documents/excel/toc"
                                toc_response = await _post_with_local_fallback(
                                    client,
                                    toc_url,
                                    json={"toc": generated_toc},
                                )
                                quality_review_rejected = False
                                if toc_response.status_code == 422:
                                    try:
                                        export_detail = (toc_response.json() or {}).get("detail", "")
                                    except Exception:
                                        export_detail = toc_response.text
                                    quality_review_rejected = (
                                        "TOC requires review before export or delivery" in str(export_detail)
                                    )
                                if toc_response.status_code == 422 and quality_review_rejected:
                                    toc_quality_status = _clean(
                                        (generated_toc.get("quality") or {}).get("status")
                                    ).lower()
                                    if toc_quality_status != "requires_review":
                                        logger.warning(
                                            "Blocking Mail 1 to %s because its ToC requires regeneration: %s",
                                            trainer_email, export_detail,
                                        )
                                        raise RuntimeError(
                                            "Mail 1 was not sent because its ToC failed quality review: "
                                            + str(export_detail)[:300]
                                        )
                                    draft_response = await _post_with_local_fallback(
                                        client, toc_url, json={"toc": generated_toc, "draft": True},
                                    )
                                    if draft_response is None or draft_response.status_code != 200 or not draft_response.content:
                                        logger.warning(
                                            "Blocking Mail 1 to %s because its ToC review draft could not be exported: %s",
                                            trainer_email, export_detail,
                                        )
                                        raise RuntimeError(
                                            "Mail 1 was not sent because its ToC failed quality review and a review draft could not be attached: "
                                            + str(export_detail)[:300]
                                        )
                                    toc_response = draft_response
                                    toc_is_review_draft = True
                                if toc_response is None:
                                    pass
                                elif toc_response.status_code == 200 and toc_response.content:
                                    toc_label = "DRAFT FOR REVIEW - TOC" if toc_is_review_draft else (
                                        "Proposed TOC" if is_proposal_flow else "Confirmed Batch TOC"
                                    )
                                    if toc_is_review_draft:
                                        toc_note = (
                                            "A draft ToC/course agenda is attached for your review. It has not passed the quality "
                                            "review and is not an approved delivery scope."
                                        )
                                    elif is_proposal_flow:
                                        toc_note = (
                                            "The proposed ToC/course agenda is attached. Please review this scope and "
                                            "confirm availability and delivery feasibility."
                                        )
                                    else:
                                        toc_note = (
                                            "The ToC/course agenda for the confirmed batch is attached. Please review this scope and "
                                            "confirm availability and delivery feasibility."
                                        )
                                    scope_attachments.append({
                                        "filename": f"{domain} - {toc_label}.xlsx",
                                        "content_base64": base64.b64encode(toc_response.content).decode(),
                                        "subtype": "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                    })
                                    if toc_note.lower() not in body.lower():
                                        body = _insert_before_signature(
                                            body,
                                            toc_note,
                                        )
                                        send_payload["body"] = body
                                else:
                                    raise RuntimeError(
                                        f"Mail 1 ToC workbook generation failed: {toc_response.status_code} "
                                        f"{toc_response.text[:300]}"
                                    )
                            except Exception:
                                # Mail 1 with a required ToC is incomplete without
                                # it. Stop this delivery rather than sending a
                                # partial email and creating a duplicate follow-up.
                                logger.exception("Could not attach generated ToC to Mail 1")
                                raise
                        elif duration_confirmed:
                            raise RuntimeError("Mail 1 ToC generation returned no ToC data")
                        else:
                            # Proposal work may start before the client fixes a
                            # duration. A clearly labelled one-day agenda gives
                            # the trainer scope to assess without inventing a
                            # confirmed schedule.
                            provisional_requirement = {**requirement, "duration_days": 1}
                            provisional_toc = await _build_toc(provisional_requirement, t, db)
                            if not provisional_toc:
                                raise RuntimeError("Mail 1 provisional ToC generation returned no ToC data")
                            toc_response = await _post_with_local_fallback(
                                client,
                                f"{DOC_SVC}/api/v1/documents/excel/toc",
                                json={"toc": provisional_toc, "draft": True},
                            )
                            if toc_response.status_code != 200 or not toc_response.content:
                                raise RuntimeError("Mail 1 provisional ToC workbook generation failed")
                            scope_attachments.append({
                                "filename": f"{domain} - Provisional 1 Day TOC.xlsx",
                                "content_base64": base64.b64encode(toc_response.content).decode(),
                                "subtype": "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            })
                            body = _insert_before_signature(
                                body,
                                "A provisional one-day ToC is attached for feasibility review. Final duration and dates are pending client confirmation.",
                            )
                            send_payload["body"] = body
                    if requires_toc and not scope_attachments and duration_confirmed:
                        raise RuntimeError("Mail 1 requires a client or generated ToC attachment")
                    if scope_attachments:
                        send_payload["attachments"] = scope_attachments
                if mail_type in {"mail1", "first"}:
                    body = _normalize_trainer_mail1_body(body)
                    body = _strip_confirmed_trainer_offer_confirmation(body, requirement)
                    if _is_proposal_requirement(requirement):
                        body = _append_missing_offer_confirmation(body, requirement, t)
                    else:
                        body = _ensure_trainer_mail1_commercial_section(body, requirement, t)
                    # The bracketed placeholders are the format example. Keep
                    # the exact-three-slot request in Mail 1 for every batch flow.
                    if "[Your available date 1]" not in body:
                        body = _insert_before_signature(
                            body,
                            f"{MAIL1_SLOT_REQUEST}\n{MAIL1_SLOT_EXAMPLES}",
                        )
                send_payload["body"] = body
                if mail_type in {"mail1", "first"}:
                    # Mail 1 is already written by _ai_trainer_mail1 when AI is
                    # on. Leaving this flag off avoids a second rewrite. A
                    # missing model key returns no draft and this confirmed
                    # body is what gets sent.
                    send_payload["ai_generate"] = False
                    send_payload["ai_context"] = {
                        "workflow": "trainer_mail1",
                        "stage": mail_type,
                        "generation": "ai" if ai_mail1_used else "confirmed_body",
                        "batch_type": "proposal" if is_proposal_flow else "confirmed",
                        "requirement_id": payload.requirement_id,
                        "batch_email_rules": _all_mail_batch_rules(requirement),
                        "trainer_name": trainer_name,
                        "technology": domain,
                    }
                elif ai_wording:
                    # Later workflow mail, including the one follow-up, is
                    # rewritten from this confirmed body only when AI is on.
                    send_payload["ai_generate"] = True
                    send_payload["ai_context"] = {
                        "workflow": "trainer_pipeline",
                        "stage": mail_type,
                        "requirement_id": payload.requirement_id,
                        "batch_type": "proposal" if is_proposal_flow else "confirmed",
                        "batch_email_rules": _all_mail_batch_rules(requirement),
                        "trainer_name": trainer_name,
                        "technology": domain,
                        "missing_items": missing_followup_details,
                    }
                else:
                    send_payload["ai_generate"] = False
                if mail_type == "mail4_reschedule_request" and payload.requirement_id:
                    # The same client-requested date must reach the trainer
                    # once only. A different date deliberately creates a new
                    # reschedule request and therefore a new key.
                    requested_date = _requested_reschedule_date_from_body(body)
                    date_key = re.sub(r"[^a-z0-9]+", "-", requested_date.lower()).strip("-") or "unspecified-date"
                    base_key = f"trainer-reschedule:{payload.requirement_id}:{trainer_id or trainer_email.lower()}:{date_key}"
                    send_payload["idempotency_key"] = base_key
                elif payload.mail_type in ("mail1", "first") and payload.requirement_id:
                    base_key = f"trainer-mail1:{payload.requirement_id}:{trainer_id or trainer_email.lower()}"
                    send_payload["idempotency_key"] = base_key
                r = await _post_with_local_fallback(client, f"{EMAIL_SVC}/api/v1/email/send", json=send_payload)
                try:
                    email_result = r.json() or {}
                except Exception:
                    email_result = {}
                already_in_progress = bool(email_result.get("already_in_progress")) if isinstance(email_result, dict) else False
                if r.status_code < 400 and already_in_progress:
                    # The browser and the backend scheduler may race to send
                    # the same Mail 1. The email service owns the idempotency
                    # key, so wait for its canonical log result instead of
                    # reporting a concurrent send as a delivery failure.
                    idempotency_key = send_payload.get("idempotency_key")
                    for _ in range(40):
                        await asyncio.sleep(0.5)
                        delivery_log = await get_delivery_status(idempotency_key) if idempotency_key else None
                        delivery_status = (delivery_log or {}).get("status")
                        if delivery_status == "sent":
                            email_result = {
                                "success": True,
                                "email_id": delivery_log.get("email_id"),
                                "sent_at": delivery_log.get("sent_at"),
                            }
                            already_in_progress = False
                            break
                        if delivery_status == "failed":
                            email_result = {
                                "success": False,
                                "email_id": delivery_log.get("email_id"),
                                "error": delivery_log.get("error_message") or "Email delivery failed",
                            }
                            already_in_progress = False
                            break
                delivery_confirmed = (
                    isinstance(email_result, dict)
                    and email_result.get("success") is not False
                    and not already_in_progress
                )
                delivery_pending = already_in_progress
                ok = r.status_code < 400 and delivery_confirmed
                if not ok:
                    if r.status_code >= 400:
                        error_message = f"{r.status_code}: {r.text[:300]}"
                    elif already_in_progress:
                        error_message = "Email is still being processed; delivery is not confirmed yet"
                    else:
                        error_message = email_result.get("error") or "Email service did not confirm delivery"
                else:
                    sent_email_id = email_result.get("email_id", "")
                    if not sent_email_id:
                        sent_log = max((
                            item for item in email_timeline
                            if item.get("direction") == "outbound" and item.get("status") == "sent"
                            and item.get("mail_type") == payload.mail_type
                            and _clean(item.get("trainer_id")) == _clean(t.get("trainer_id"))
                            and trainer_email.lower() in {
                                _clean(item.get("recipient")).lower(), _clean(item.get("to_email")).lower(),
                            }
                        ), key=lambda item: str(item.get("created_at") or item.get("sent_at") or ""), default=None)
                        sent_email_id = (sent_log or {}).get("email_id", "")
                    await asyncio.sleep(1.5)
        except Exception as exc:
            logger.error("Email send failed for %s: %s", trainer_email, exc)
            ok = False
            error_message = str(exc)

        results.append({
            "trainer_id": t.get("trainer_id"),
            "email": trainer_email,
            "status": "sent" if ok else ("sending" if delivery_pending else "failed"),
            "email_id": sent_email_id,
            "error_message": error_message,
        })
        if not ok and _is_mail_quota_error(error_message):
            quota_blocked = True

        now = datetime.utcnow()
        set_fields = {
            "top_trainers.$.last_mail_type_attempted": payload.mail_type,
            "top_trainers.$.last_mail_attempted_at": now,
        }
        if ok:
            waiting_stage_by_mail_type = {
                "mail1": "waiting_reply1",
                "first": "waiting_reply1",
                "mail1_reminder": "waiting_reply1",
                "mail1_question_redirect": "waiting_reply1",
                "mail2": "waiting_reply2",
                "mail2_followup": "waiting_reply2",
                "commercial_negotiation": "waiting_reply2",
                "trainer_rate_discussion": "waiting_reply2",
            }
            final_pipeline_status = "toc_requested" if auto_toc_sent else waiting_stage_by_mail_type.get(payload.mail_type, payload.mail_type)
            current_status = _clean(t.get("pipeline_status")).lower()
            has_details = bool(t.get("trainer_details_received_at") or t.get("mail2_replied_at"))
            has_client_commercial = bool(
                t.get("client_commercial_sent")
                or t.get("client_commercial_sent_at")
                or _clean(t.get("commercial_status")).lower() in {"sent_to_client", "accepted_by_trainer", "approved_by_client"}
            )
            if final_pipeline_status == "waiting_reply2" and (
                current_status in {"details_received", "slot_booked", "interview_scheduled", "selected", "toc_requested", "training_confirmed"}
                or has_details
                or has_client_commercial
            ):
                final_pipeline_status = current_status if current_status in {"slot_booked", "interview_scheduled", "selected", "toc_requested", "training_confirmed"} else "details_received"
            final_mail_type = "mail6_toc" if auto_toc_sent else payload.mail_type
            set_fields.update({
                "top_trainers.$.pipeline_status": final_pipeline_status,
                "top_trainers.$.last_mail_type": final_mail_type,
                "top_trainers.$.last_mailed_at": now,
                "top_trainers.$.last_mail_error": "",
            })
            if sent_email_id:
                set_fields[f"top_trainers.$.{final_mail_type}_email_id"] = sent_email_id
                if final_mail_type in {"mail1", "mail1_reminder"}:
                    set_fields["top_trainers.$.mail1_email_id"] = sent_email_id
                    set_fields["top_trainers.$.mail1_sent_at"] = now
            if mail_type == "mail4_reschedule_request":
                # Manual and automatic reschedules use the same downstream
                # state machine: trainer supplies exactly three slots, client
                # chooses one, then email-service creates the replacement Meet.
                set_fields.update({
                    "top_trainers.$.pipeline_status": "interview_reschedule_requested",
                    "top_trainers.$.slot_status": "reschedule_waiting_trainer",
                    "top_trainers.$.reschedule_requested": True,
                    "top_trainers.$.reschedule_requested_by": "client",
                    "top_trainers.$.reschedule_requested_date": _requested_reschedule_date_from_body(payload.body),
                    "top_trainers.$.reschedule_forward_email_id": sent_email_id,
                    "top_trainers.$.last_mail_type": "mail4_reschedule_request",
                })
        else:
            set_fields["top_trainers.$.last_mail_error"] = "" if delivery_pending else (error_message or "Email delivery failed")
            if payload.mail_type in ("mail1", "first"):
                # Keep a failed first outreach eligible for the AI Pipeline's
                # automatic retry instead of leaving a stale waiting_reply1 state.
                set_fields["top_trainers.$.pipeline_status"] = "pending"

        await db["shortlists"].update_one(
            {"requirement_id": payload.requirement_id, "top_trainers.trainer_id": t.get("trainer_id")},
            {"$set": set_fields},
        )

    sent = sum(1 for r in results if r["status"] == "sent")
    already_sent = sum(1 for r in results if r["status"] == "skipped_already_sent")
    completed = sent + already_sent
    pending = sum(1 for r in results if r["status"] == "sending")
    failed = len(results) - completed - pending
    # An idempotency skip is a completed delivery from an earlier attempt,
    # not a failed send. Keep the actual new-send count separate for audit.
    success = completed > 0 and failed == 0 and pending == 0
    return {
        "success": success,
        "sent": sent,
        "already_sent": already_sent,
        "completed": completed,
        "failed": failed,
        "pending": pending,
        "total": len(results),
        "error": "" if success else (results[0].get("error_message") if results else "No emails were sent"),
        "results": results,
    }


@router.post("/send-toc-correction")
async def send_missing_toc_followup(
    payload: TocCorrectionRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Send a corrected ToC separately when Mail 1 went out without its workbook."""
    requirement_id = _clean(payload.requirement_id)
    trainer_id = _clean(payload.trainer_id)
    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    requirement = await get_requirement(requirement_id)
    trainer = next(
        (item for item in shortlist.get("top_trainers") or [] if _clean(item.get("trainer_id")) == trainer_id),
        None,
    )
    if not requirement or not trainer:
        raise HTTPException(404, "Requirement or shortlisted trainer not found")

    email_timeline = await get_requirement_email_timeline(requirement_id, limit=500)
    prior_mail1 = [
        item for item in email_timeline
        if _clean(item.get("trainer_id")) == trainer_id
        and item.get("mail_type") in {"mail1", "first"}
        and item.get("direction") == "outbound" and item.get("status") == "sent"
    ]
    if not prior_mail1:
        return {"success": False, "status": "skipped", "message": "No successfully sent Mail 1 was found"}
    has_toc_attachment = any(
        any("toc" in str(name).lower() for name in (item.get("attachment_names") or []))
        for item in prior_mail1
    )
    if has_toc_attachment:
        return {"success": True, "status": "already_attached", "message": "A ToC workbook was already sent"}

    existing_followup = next((
        item for item in email_timeline
        if _clean(item.get("trainer_id")) == trainer_id
        and item.get("mail_type") == "mail1_toc_correction"
        and item.get("direction") == "outbound" and item.get("status") == "sent"
    ), None)
    if existing_followup:
        return {"success": True, "status": "already_sent", **existing_followup}

    trainer_email = _clean(trainer.get("email") or trainer.get("trainer_email"))
    if not trainer_email:
        return {"success": False, "status": "needs_email", "message": "Trainer email is missing"}

    generated_toc = await _build_toc(requirement, trainer, db)
    if not generated_toc:
        return {"success": False, "status": "quality_review", "message": "ToC generation did not return a curriculum"}
    quality = generated_toc.get("quality") or {}
    evaluation = quality.get("content_evaluation") or {}
    toc_is_approved = quality.get("status") == "approved" or (
        quality.get("automatic_review") is True
        and not quality.get("validation_errors")
        and not evaluation.get("blocking_issues")
        and evaluation.get("status") != "fail"
    )
    if not toc_is_approved:
        return {
            "success": False,
            "status": "quality_review",
            "message": "ToC still has unresolved quality warnings",
            "quality": {
                "status": quality.get("status"),
                "validation_errors": quality.get("validation_errors") or [],
                "blocking_issues": evaluation.get("blocking_issues") or [],
            },
        }

    toc_id = _clean(generated_toc.get("toc_id") or quality.get("toc_id"))
    async with httpx.AsyncClient(timeout=60) as client:
        export = await _post_with_local_fallback(
            client,
            f"{DOC_SVC}/api/v1/documents/excel/toc",
            json={"toc": generated_toc},
        )
        if export.status_code != 200 or not export.content:
            return {"success": False, "status": "export_failed", "message": export.text[:300]}

        filename = f"{_clean(requirement.get('technology_needed') or requirement.get('domain') or 'Training')} - Course ToC.xlsx"
        send_payload = {
            "to": trainer_email,
            "subject": f"Course ToC - {_clean(requirement.get('technology_needed') or requirement.get('domain') or 'Training')}",
            "body": (
                f"Dear {_clean(trainer.get('name') or trainer.get('trainer_name')) or 'Trainer'},\n\n"
                "Please find the corrected course ToC attached for the training requirement. "
                "Please review the scope and confirm feasibility.\n\nRegards,\nClahan Technologies"
            ),
            "mail_type": "mail1_toc_correction",
            "trainer_id": trainer_id,
            "trainer_name": _clean(trainer.get("name") or trainer.get("trainer_name")),
            "requirement_id": requirement_id,
            "idempotency_key": f"trainer-toc-correction:{requirement_id}:{trainer_id}:{toc_id or 'latest'}",
            "attachments": [{
                "filename": filename,
                "content_base64": base64.b64encode(export.content).decode(),
                "subtype": "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            }],
        }
        response = await client.post(f"{EMAIL_SVC}/api/v1/email/send", json=send_payload)
        try:
            result = response.json() or {}
        except Exception:
            result = {}
        if response.status_code >= 400 or result.get("success") is not True:
            return {"success": False, "status": "send_failed", "message": result.get("error") or response.text[:300]}

    sent_at = result.get("sent_at") or datetime.utcnow()
    email_id = result.get("email_id") or ""
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.toc_correction_email_id": email_id,
            "top_trainers.$.toc_correction_sent_at": sent_at,
            "top_trainers.$.toc_delivery_status": "sent",
        }},
    )
    return {"success": True, "status": "sent", "email_id": email_id, "sent_at": sent_at}


async def _legacy_send_interview_link(
    payload: SendInterviewLinkRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Legacy implementation retained only for old data migration; it has no API route."""
    req = await get_requirement(payload.requirement_id)
    shortlist = await db["shortlists"].find_one({"requirement_id": payload.requirement_id}, {"_id": 0}) or {}
    trainer = await db["trainers"].find_one({"trainer_id": payload.trainer_id}, {"_id": 0}) or {}
    shortlist_trainer = next(
        (t for t in shortlist.get("top_trainers") or [] if str(t.get("trainer_id") or "") == str(payload.trainer_id or "")),
        {},
    )
    email = _clean(payload.to_email or trainer.get("email") or shortlist_trainer.get("email") or shortlist_trainer.get("trainer_email"))
    name = _clean(payload.trainer_name or trainer.get("name") or shortlist_trainer.get("name") or shortlist_trainer.get("trainer_name")) or "Trainer"
    technology = _clean(
        payload.technology
        or req.get("technology_needed")
        or req.get("technology")
        or req.get("domain")
        or shortlist.get("technology_needed")
    ) or "training"
    interview_date = _clean(payload.interview_date or payload.date_time)
    platform = _clean(payload.platform) or "Google Meet"
    client_email = _clean(
        payload.client_email
        or req.get("client_email")
        or req.get("contact_email")
        or shortlist.get("client_email")
    )
    client_name = _clean(
        payload.client_name
        or req.get("client_name")
        or req.get("client_company")
        or shortlist.get("client_name")
    ) or "Client"
    link_mail_type = _clean(payload.mail_type) or "mail4"

    if not email:
        raise HTTPException(400, "Trainer email not found")
    if not client_email:
        raise HTTPException(400, "Client email not found; cannot send the meeting link to the client")
    if not _clean(payload.interview_link):
        now = datetime.utcnow()
        await db["shortlists"].update_one(
            {"requirement_id": payload.requirement_id, "top_trainers.trainer_id": payload.trainer_id},
            {"$set": {
                "top_trainers.$.pipeline_status": "calendar_failed_manual_review",
                "top_trainers.$.slot_status": "calendar_failed_no_mail_sent",
                "top_trainers.$.interview_link": "",
                "top_trainers.$.meet_link": "",
                "top_trainers.$.last_mail_type_attempted": link_mail_type,
                "top_trainers.$.last_mail_attempted_at": now,
                "top_trainers.$.last_mail_error": "Meeting link missing; interview schedule mail was not sent.",
                "top_trainers.$.updated_at": now,
                "updated_at": now,
            }},
        )
        raise HTTPException(400, "Meeting link missing; interview schedule mail was not sent. Please create/fix the Meet link and try again.")

    trainer_message = _trainer_interview_message(
        trainer_name=name,
        technology=technology,
        requirement_id=payload.requirement_id,
        interview_date=interview_date,
        platform=platform,
        interview_link=payload.interview_link,
    )
    trainer_calendar_invite = _interview_calendar_invite(
        attendee_name=name,
        attendee_email=email,
        technology=technology,
        interview_date=payload.date_time or payload.interview_date or "",
        interview_link=payload.interview_link,
    )
    client_message = _client_interview_message(
        client_name=client_name,
        trainer_name=name,
        technology=technology,
        requirement_id=payload.requirement_id,
        interview_date=interview_date,
        platform=platform,
        interview_link=payload.interview_link,
    )
    client_calendar_invite = _interview_calendar_invite(
        attendee_name=client_name,
        attendee_email=client_email,
        technology=technology,
        interview_date=payload.date_time or payload.interview_date or "",
        interview_link=payload.interview_link,
    )

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            trainer_response = await client.post(f"{EMAIL_SVC}/api/v1/email/send", json={
                "to": email,
                "subject": trainer_message["subject"],
                "body": trainer_message["body"],
                "mail_type": link_mail_type,
                "trainer_id": payload.trainer_id,
                "trainer_name": name,
                "requirement_id": payload.requirement_id,
                "smtp_config": payload.smtp_config,
                "calendar_invite": trainer_calendar_invite,
            })
            trainer_response.raise_for_status()
            trainer_sent = trainer_response.json()

            client_response = await client.post(f"{EMAIL_SVC}/api/v1/email/send", json={
                "to": client_email,
                "subject": client_message["subject"],
                "body": client_message["body"],
                "mail_type": "client_interview_schedule",
                "trainer_id": payload.trainer_id,
                "trainer_name": name,
                "requirement_id": payload.requirement_id,
                "smtp_config": payload.smtp_config,
                "calendar_invite": client_calendar_invite or None,
                # The email service checks the one global AI/template switch.
                # It can improve wording only; the fixed body is the fallback
                # and the link/date/calendar invite remain authoritative.
                "ai_generate": True,
                "ai_context": {
                    "workflow": "client_interview_confirmation",
                    "batch_type": "proposal" if _is_proposal_requirement(req) else "confirmed",
                    "requirement_id": payload.requirement_id,
                    "client_name": client_name,
                    "trainer_name": name,
                    "technology": technology,
                    "interview_date": interview_date,
                    "meeting_link": payload.interview_link,
                    "calendar_invite_attached": bool(client_calendar_invite),
                },
            })
            client_response.raise_for_status()
            client_sent = client_response.json()
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc

    now = datetime.utcnow()
    trainer_email_id = trainer_sent.get("email_id", "")
    client_email_id = client_sent.get("email_id", "")
    common_fields = {
        "requirement_id": payload.requirement_id,
        "trainer_id": payload.trainer_id,
        "trainer_name": name,
        "trainer_email": email,
        "client_email": client_email,
        "client_name": client_name,
        "technology": technology,
        "domain": technology,
        "interview_scheduled": True,
        "interview_date": interview_date,
        "date_time_text": interview_date,
        "interview_link": payload.interview_link,
        "meet_link": payload.interview_link,
        "platform": platform,
        "updated_at": now,
    }
    if trainer_email_id:
        await update_delivery_log(trainer_email_id, {
                **common_fields,
                "to_email": email,
                "trainer_email_sent": True,
                "client_email_sent": True,
                "client_interview_email_id": client_email_id,
            })
    if client_email_id:
        await update_delivery_log(client_email_id, {
                **common_fields,
                "to_email": client_email,
                "trainer_email_sent": True,
                "client_email_sent": True,
                "trainer_interview_email_id": trainer_email_id,
                "source_trainer_email_id": trainer_email_id,
            })

    await db["shortlists"].update_one(
        {"requirement_id": payload.requirement_id, "top_trainers.trainer_id": payload.trainer_id},
        {"$set": {
            "top_trainers.$.pipeline_status": "interview_scheduled",
            "top_trainers.$.slot_status": "interview_link_sent",
            "top_trainers.$.mail4_email_id": trainer_email_id,
            "top_trainers.$.client_mail4_email_id": client_email_id,
            "top_trainers.$.mail4_sent_at": now,
            "top_trainers.$.client_mail4_sent_at": now,
            "top_trainers.$.interview_scheduled_at": now,
            "top_trainers.$.interview_date": interview_date,
            "top_trainers.$.interview_link": payload.interview_link,
            "top_trainers.$.meet_link": payload.interview_link,
            "top_trainers.$.client_email_sent": True,
            "top_trainers.$.trainer_email_sent": True,
            "top_trainers.$.last_mail_type": link_mail_type,
            "top_trainers.$.last_mail_type_attempted": link_mail_type,
            "top_trainers.$.last_mail_attempted_at": now,
            "top_trainers.$.last_mailed_at": now,
            "top_trainers.$.last_mail_error": "",
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }},
    )

    return {
        "success": True,
        "trainer_sent_to": email,
        "client_sent_to": client_email,
        "trainer_email_id": trainer_email_id,
        "client_email_id": client_email_id,
        "interview_link": payload.interview_link,
    }


@router.post("/send-client-slots")
async def send_client_slots(
    payload: SendClientSlotsRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Build and automatically deliver a complete client handoff package."""
    req = await get_requirement(payload.requirement_id)
    shortlist = await db["shortlists"].find_one({"requirement_id": payload.requirement_id}, {"_id": 0}) or {}
    handoff_generation_mode = await get_generation_mode()
    trainer = next(
        (t for t in shortlist.get("top_trainers") or [] if str(t.get("trainer_id") or "") == str(payload.trainer_id or "")),
        {},
    )
    if not req or not trainer:
        raise HTTPException(404, "Requirement and shortlisted trainer are required")
    email_timeline = await get_requirement_email_timeline(payload.requirement_id, limit=500)
    trainer_name = _clean(payload.trainer_name or trainer.get("name") or trainer.get("trainer_name")) or "Trainer"
    client_email = payload.client_email
    if not client_email:
        client_email = req.get("client_email", "")

    if not client_email:
        raise HTTPException(400, "client_email is required")

    slots_text = _clean(payload.slot_text or trainer.get("slot_reply_text"))
    if not slots_text:
        slots_text = "\n".join(
            f"Slot {i+1}: {s.get('date_display') or s.get('date', '')} {s.get('time_display') or s.get('time', '')}".strip()
            for i, s in enumerate(payload.slots)
            if _clean(s.get("date_display") or s.get("date") or s.get("time_display") or s.get("time"))
        )
    slots_text = _clean(slots_text)
    if not slots_text:
        raise HTTPException(400, "Trainer slots are required before sending to client")
    slot_count = _dated_slot_option_count(slots_text)
    if slot_count != 3:
        raise HTTPException(400, "Exactly three future dated trainer interview slots are required before sending to the client")
    formatted_slots_text = _format_client_slot_lines(slots_text)

    # Client handoff is always idempotent. Extra request fields cannot bypass it.
    existing = max((
        item for item in email_timeline
        if item.get("direction") == "outbound" and item.get("status") == "sent"
        and item.get("mail_type") == "client_slots"
        and _clean(item.get("trainer_id")) == _clean(payload.trainer_id)
    ), key=lambda item: str(item.get("created_at") or item.get("sent_at") or ""), default=None)
    existing_slots = _clean(existing.get("slot_text") if existing else "")
    existing_body = _clean(existing.get("body") if existing else "")
    existing_is_placeholder = (
        not existing_slots
        and "availability slots will be shared shortly" in existing_body.lower()
    )
    # A prior retry may have marked the email sent even though handoff
    # attachments were never generated (for example, lab-cost generation
    # failed). Treat that record as incomplete so a later request can build
    # and deliver the full document package.
    existing_is_incomplete = bool(
        existing and str(existing.get("error_detail") or "").strip()
    )
    if existing and not existing_is_placeholder and not existing_is_incomplete:
        now = datetime.utcnow()
        await db["shortlists"].update_one(
            {"requirement_id": payload.requirement_id, "top_trainers.trainer_id": payload.trainer_id},
            {"$set": {
                "top_trainers.$.client_slots_sent": True,
                "top_trainers.$.client_slots_sent_at": existing.get("sent_at") or now,
                "top_trainers.$.client_slots_email_id": existing.get("email_id", ""),
                "top_trainers.$.slot_status": "sent_to_client",
                "top_trainers.$.slot_reply_text": existing_slots or slots_text,
                "top_trainers.$.client_slot_error": "",
                "top_trainers.$.client_handoff_error_detail": "",
                "top_trainers.$.client_handoff_retry_after": None,
                "pipeline_summary.current_stage": "client_handoff_sent",
                "pipeline_summary.client_handoff_completed": True,
                "updated_at": now,
            }},
        )
        return {
            "success": True,
            "already_sent": True,
            "email_id": existing.get("email_id"),
            "sent_to": existing.get("to_email") or existing.get("recipient"),
            "slots_count": slot_count,
        }

    if not _confirmed_training_dates(req) and not _is_proposal_requirement(req) and _confirmed_training_duration_days(req) is None:
        raise HTTPException(
            422,
            "Client handoff is waiting for confirmed training dates. The requirement will resume automatically when dates are added.",
        )

    from app.handoff import package_key, package_response, deliver_approved_package
    cached = await db["client_handoff_packages"].find_one({
        "_id": package_key(payload.requirement_id, payload.trainer_id),
    })
    if cached:
        if cached["status"] == "needs_input":
            from shared.handoff_inputs import handoff_input_version
            if cached.get("input_version") == handoff_input_version(req):
                return package_response(cached)
            removed = await db["client_handoff_packages"].delete_one({
                "_id": cached["_id"], "package_id": cached["package_id"], "status": "needs_input",
            })
            if not removed.deleted_count:
                raise HTTPException(409, "Client package is being rebuilt")
            cached = None
    if cached:
        if cached["status"] == "approved":
            retry_at = cached.get("retry_after")
            if retry_at and retry_at > datetime.utcnow():
                return {"success": False, "retry_pending": True, "retry_after": retry_at,
                        "message": "Approved handoff is queued for retry"}
            return await deliver_approved_package(db, cached)
        return package_response(cached)

    trainer_email_for_reply = _clean(trainer.get("email") or trainer.get("trainer_email")).lower()
    latest_detail_reply = max((
        item for item in email_timeline
        if item.get("direction") in {"inbound", "received"}
        and item.get("mail_type") in {"mail1", "mail2_followup", "trainer_auto_reply", "mail2"}
        and (
            _clean(item.get("trainer_id")) == _clean(payload.trainer_id)
            or trainer_email_for_reply in {
                _clean(item.get("from_email")).lower(), _clean(item.get("sender")).lower(),
            }
        )
    ), key=lambda item: str(item.get("created_at") or item.get("sent_at") or ""), default=None)
    if latest_detail_reply:
        reply_text = _clean(latest_detail_reply.get("body") or latest_detail_reply.get("reply_text") or latest_detail_reply.get("body_snippet"))
        if reply_text:
            trainer = {
                **trainer,
                "reply_text": trainer.get("reply_text") or reply_text,
                "last_reply_snippet": trainer.get("last_reply_snippet") or reply_text[:800],
                "details_reply_text": trainer.get("details_reply_text") or reply_text,
            }
    provided_details_text = _clean(payload.trainer_details_text)
    if provided_details_text:
        trainer = {
            **trainer,
            "reply_text": provided_details_text,
            "last_reply_snippet": provided_details_text[:800],
            "details_reply_text": provided_details_text,
            "trainer_details_text": provided_details_text,
        }

    technology = _clean(req.get("technology_needed") or req.get("technology") or req.get("domain")) or "training"
    client_name = _clean(payload.client_name or req.get("client_name") or req.get("client_company")) or "Client"
    provisional_scope = not bool(
        _clean(req.get("duration_text") or req.get("duration") or req.get("duration_days") or req.get("duration_hours"))
        and _clean(req.get("training_dates") or req.get("preferred_dates") or req.get("dates") or req.get("timeline"))
    )
    attachments: List[Dict[str, str]] = []
    requested_evidence = requested_documents(req)
    if requested_evidence:
        evidence_attachments = await _requested_trainer_evidence(
            db, payload.requirement_id, trainer, requested_evidence,
            _clean(trainer.get("name") or trainer.get("trainer_name")),
        )
        if len(evidence_attachments) != len(requested_evidence):
            raise HTTPException(
                422,
                "Requested trainer documents need review before client handoff. "
                "Each document must be readable, match its requested type, and name the shortlisted trainer.",
            )
        attachments.extend(evidence_attachments)
    # A valid three-slot reply triggers one complete client handoff. Include
    # the profile, ToC, lab workbook, and slots as a single package even when
    # the original requirement did not separately enumerate every document.
    wants_profile = True
    _, _, wants_lab_cost = _requested_client_attachments(req)
    confirmed_handoff = not _is_proposal_requirement(req)
    broad_lab_delivery_note = bool(re.search(
        r"\blab(?:oratory)?\s+(?:requirements?|required\s+tools?|setup|access|support|availability|preference|environment)\b"
        r"|\b(?:local|cloud)\s+lab(?:oratory)?\b"
        r"|\blab(?:oratory)?\b.{0,80}\b(?:required\s+tools?|local|cloud|access)\b",
        _client_requirement_text(req), flags=re.IGNORECASE | re.DOTALL,
    ))
    # The complete trainer-to-client package includes a lab estimate even when
    # no separate lab-cost phrase was captured. A broad setup/access note is
    # not a price request and suppresses the workbook while preserving delivery.
    wants_lab_cost = not broad_lab_delivery_note
    client_toc_supplied = _has_client_supplied_toc(req)
    profile_pdf = None
    profile_selection: Dict[str, Any] = {"source": "database", "score": 0.0}
    if wants_profile:
        profile_selection = await _select_client_profile(
            db, trainer, payload.requirement_id, technology,
        )
        if profile_selection.get("source") != "database":
            # The newest trainer-provided document wins only when its actual
            # requirement evidence scores higher than the reviewed database
            # profile. It is forwarded unchanged except for an approved PDF
            # addendum, which never alters its original pages.
            selected_content = profile_selection.get("content")
            selected_filename = _clean(profile_selection.get("filename"))
            if selected_content and selected_filename.lower().endswith(".pdf"):
                profile_pdf = _edit_submitted_trainer_pdf(selected_content, trainer, technology)
            elif selected_content:
                profile_pdf = selected_content
        else:
            # A weaker, missing, or unreadable uploaded resume never prevents
            # the client handoff. Build a presentation copy from the reviewed
            # database record instead.
            profile_pdf = await _generate_trainer_profile_pdf(trainer, technology)
            if not profile_pdf:
                logger.warning(
                    "Cannot create client profile copy for %s: no usable trainer profile data",
                    payload.trainer_id,
                )
    if profile_pdf:
        selected_filename = _clean(profile_selection.get("filename"))
        profile_filename = (
            f"{trainer_name} - Updated Profile{selected_filename[selected_filename.rfind('.'):]}"
            if profile_selection.get("source") != "database" and "." in selected_filename
            else f"{trainer_name} - Client Aligned Profile.pdf"
        )
        attachments.append({
            "filename": profile_filename,
            "content_base64": base64.b64encode(profile_pdf).decode(),
            "subtype": _profile_attachment_subtype(profile_filename),
        })
    else:
        raise HTTPException(502, "Could not generate the required trainer profile for the client handoff")

    # Mail 1 already sent the ToC to the trainer. A confirmed client handoff
    # does not attach it again. The client-supplied ToC, when present, or the
    # generated ToC otherwise, is only the input to the lab-cost workbook.
    # Proposal handoffs keep the existing ToC attachment.
    client_toc_topics = _client_supplied_toc_topics(req)
    client_toc_attachments = [] if confirmed_handoff else (
        _client_toc_scope_attachments(req) if client_toc_supplied else []
    )
    # Missing dates alone must not shrink a stated duration to one day.
    from shared.requirement_duration import training_duration
    stated_duration = training_duration(req)
    provisional_one_day = provisional_scope and not (
        stated_duration.get("duration_days") or stated_duration.get("duration_hours")
    )
    toc_requirement = {**req, "duration_days": 1} if provisional_one_day else req
    toc_data = await _build_toc(toc_requirement, trainer, db)
    if confirmed_handoff and not toc_data and client_toc_topics:
        toc_data = {
            "title": technology,
            "source": "client_supplied_toc",
            "days": [
                {"day": index + 1, "topic": topic, "focus_area": topic, "title": topic}
                for index, topic in enumerate(client_toc_topics)
            ],
        }
    if toc_data and not client_toc_attachments and not confirmed_handoff:
        from shared.toc_quality import toc_delivery_error
        quality_error = toc_delivery_error(toc_data)
        if quality_error:
            raise HTTPException(422, detail={
                "message": quality_error,
                "review_warnings": (toc_data.get("quality") or {}).get("review_warnings") or [],
                "missing_requested_topics": (toc_data.get("quality") or {}).get("missing_requested_topics") or [],
            })
    toc_attachment: Optional[bytes] = None
    _, wants_toc, _ = _requested_client_attachments(req)
    if confirmed_handoff and not wants_toc:
        # The ToC stays off the client email. A missing workbook input is
        # recorded later; it does not drop the profile and the three slots.
        pass
    elif client_toc_attachments:
        attachments.extend(client_toc_attachments)
    elif toc_data:
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                toc_response = await _post_with_local_fallback(
                    client,
                    f"{DOC_SVC}/api/v1/documents/excel/toc",
                    # The client handoff uses the system-generated agenda as
                    # the proposed delivery scope.  It must flow through the
                    # automated pipeline without a separate ToC approval.
                    json={"toc": toc_data, "draft": True},
                )
            if toc_response.status_code == 200 and toc_response.content:
                toc_attachment = toc_response.content
            else:
                raise RuntimeError(
                    f"Client handoff ToC workbook generation failed: {toc_response.status_code} "
                    f"{toc_response.text[:300]}"
                )
        except Exception:
            logger.exception("Could not generate the required client-handoff ToC")
            raise HTTPException(502, "Could not generate the required ToC attachment for the client handoff")
    else:
        raise HTTPException(502, "Could not generate the required ToC for the client handoff")
    if toc_attachment and (not confirmed_handoff or wants_toc):
        attachments.append({
            "filename": f"{technology} - Training ToC.xlsx",
            "content_base64": base64.b64encode(toc_attachment).decode(),
            "subtype": "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        })
        # The same ToC as a client course outline. Optional: the workbook is
        # the required attachment, so a PDF failure never blocks the handoff.
        try:
            toc_pdf = await _generate_toc_pdf(toc_data)
        except Exception:
            logger.warning("Client-handoff course-outline PDF failed for %s", technology, exc_info=True)
            toc_pdf = None
        if toc_pdf and toc_pdf.startswith(b"%PDF"):
            attachments.append({
                "filename": f"{technology} - Course Outline.pdf",
                "content_base64": base64.b64encode(toc_pdf).decode(),
                "subtype": "pdf",
            })

    lab_cost_attachments: List[Tuple[str, bytes]] = []
    lab_error = ""
    # The workbook is part of every trainer-to-client handoff. Missing usage
    # inputs use the approved one-person / three-hour AWS Mumbai baseline;
    # pricing or document failures must keep the handoff pending rather than
    # sending a partial package or asking the client to supply those defaults.
    explicit_lab_workbook = True
    requested_providers: List[str] = []
    # The document service refreshes FX and cloud prices for each new quote.
    # Missing provider/region use the approved AWS Mumbai estimate baseline.
    if wants_lab_cost:
        req = dict(req)
        default_regions = {"aws": "ap-south-1", "azure": "centralindia", "gcp": "asia-south1"}
        update_defaults = {}
        supplied_provider = _clean(req.get("cloud_provider"))
        req["cloud_provider"] = supplied_provider or "aws"
        if not supplied_provider:
            update_defaults["cloud_provider"] = "aws"
        providers = [provider for provider in default_regions
                     if re.search(rf"\b{provider}\b", req["cloud_provider"].lower())]
        if len(providers) > 1:
            saved_regions = dict(req.get("cloud_regions") or {})
            regions = dict(saved_regions)
            for provider in providers:
                regions.setdefault(provider, default_regions[provider])
            req["cloud_regions"] = regions
            if regions != saved_regions:
                update_defaults["cloud_regions"] = regions
        elif not _clean(req.get("cloud_region")):
            region = default_regions.get((providers or ["aws"])[0], "ap-south-1")
            req["cloud_region"] = region
            update_defaults["cloud_region"] = region
        if update_defaults:
            await update_requirement_finance_status(payload.requirement_id, update_defaults)
    raw_participants = req.get("participant_count")
    if raw_participants in (None, ""):
        raw_participants = req.get("participants")
    raw_lab_hours = req.get("lab_hours_per_day")
    # User-approved estimate baseline: one learner, three lab hours per day.
    # Explicit invalid values still reach validation rather than being replaced.
    from shared.lab_cost_inputs import lab_quote_scope, current_quote_expiry
    sample_quote = raw_participants in (None, "")
    lab_toc, supplied_participant_count, supplied_lab_hours = lab_quote_scope(
        toc_data, raw_participants, raw_lab_hours)
    quote_expiries = []
    lab_quote_requests = []
    participant_count = supplied_participant_count
    lab_hours_per_day = supplied_lab_hours
    lab_defaults_used = raw_participants in (None, "") or raw_lab_hours in (None, "")
    # Lab-cost workbooks cover 1 to 30 training days. A longer programme cannot be
    # costed automatically: stop once (422, not retried) when the client asked for
    # the estimate, otherwise send the handoff without it.
    toc_days = sum(max(1, int(_safe_float(day.get("duration_days") or day.get("days") or 1, 1)))
                   for day in lab_toc.get("days") or [] if isinstance(day, dict))
    if AUTO_ATTACH_LAB_COST_WORKBOOK and wants_lab_cost and toc_data and toc_days > 30:
        if explicit_lab_workbook:
            raise HTTPException(422, f"Lab-cost workbooks support 1 to 30 training days; this ToC has {toc_days} days. "
                                     "Prepare the lab estimate manually.")
        logger.warning("Skipping inferred lab-cost workbook: %s training days exceed the 30-day workbook", toc_days)
        wants_lab_cost = False
    # Lab costing is required only when the client requested it.
    if AUTO_ATTACH_LAB_COST_WORKBOOK and wants_lab_cost and toc_data:
        requested_providers = [
            provider for provider in ("aws", "azure", "gcp")
            if re.search(rf"\b{provider}\b", _clean(req.get("cloud_provider")).lower())
        ]
        if not requested_providers:
            requested_providers = [_clean(req.get("cloud_provider")).lower() or "aws"]
        # Price each provider separately before consolidating the verified
        # estimates into one client-facing worksheet.
        # The regions below are the supported India rate-card regions; an
        # explicit per-provider region in cloud_regions takes precedence.
        configured_regions = req.get("cloud_regions") or {}
        if not isinstance(configured_regions, dict):
            configured_regions = {}
        default_regions = {"aws": "ap-south-1", "azure": "centralindia", "gcp": "asia-south1"}
        provider_inputs = [
            (provider, _clean(configured_regions.get(provider)) or (
                _clean(req.get("cloud_region")) or default_regions.get(provider, "") if len(requested_providers) == 1 else default_regions.get(provider, "")
            ))
            for provider in requested_providers
        ]
        required_lab_inputs = {
            "participant_count": supplied_participant_count,
            "lab_hours_per_day": supplied_lab_hours,
            "cloud_provider": _clean(req.get("cloud_provider")),
            # A single-provider request must name its region. Multi-cloud
            # requests use the provider-specific rate-card defaults above.
            "cloud_region": _clean(req.get("cloud_region")) if len(requested_providers) == 1 else "multi-provider",
        }
        missing_lab_inputs = [name for name, value in required_lab_inputs.items() if not value]
        if missing_lab_inputs:
            # Handoff can proceed without a workbook when the requirement
            # does not identify a provider or region; the lab estimate stays
            # pending until those inputs are supplied.
            logger.warning("Skipping lab-cost workbook; missing inputs: %s", missing_lab_inputs)
            requested_providers = []
        from shared.lab_cost_inputs import validate_lab_cost_inputs
        checked_provider_inputs = []
        try:
            for provider, region in provider_inputs:
                checked_provider_inputs.append(validate_lab_cost_inputs({
                    "cloud_provider": provider,
                    "cloud_region": region,
                    "hours_per_day": supplied_lab_hours,
                    "participant_count": supplied_participant_count,
                }, require_fx=False))
        except (ValueError, TypeError) as exc:
            if not confirmed_handoff:
                raise HTTPException(422, detail=str(exc)) from exc
            lab_error = str(exc)
            checked_provider_inputs = []
            requested_providers = []
        if checked_provider_inputs:
            participant_count = checked_provider_inputs[0]["participant_count"]
            lab_hours_per_day = checked_provider_inputs[0]["hours_per_day"]
        try:
            if not checked_provider_inputs:
                raise RuntimeError(lab_error or "lab-cost inputs are not usable")
            # The standard corporate-training baseline uses self-managed
            # Minikube/Kind on learner environments. Managed Kubernetes and
            # related cloud charges are included only when explicitly asked
            # for in the client requirement.
            from shared.lab_planning import default_cloud_mapping
            lab_mappings = {}
            for checked in checked_provider_inputs:
                mapping = default_cloud_mapping(lab_toc, {
                    "participant_count": participant_count,
                    "cloud_provider": checked["cloud_provider"],
                    "k8s_worker_nodes": 1,
                    "storage_gb": 10,
                })
                lab_mappings[checked["cloud_provider"]] = mapping
            if handoff_generation_mode == "ai":
                try:
                    from openai import AsyncOpenAI
                    from shared.lab_planning import plan_resources
                    async with AsyncOpenAI(api_key=settings.OPENAI_API_KEY) as planner:
                        for checked in checked_provider_inputs:
                            lab_mappings[checked["cloud_provider"]] = await plan_resources('ai', lab_toc, {
                                "participant_count": participant_count,
                                "hours_per_day": lab_hours_per_day,
                                "cloud_provider": checked["cloud_provider"],
                            }, planner, settings.OPENAI_MODEL)
                except Exception as exc:
                    logger.warning("AI lab planning failed; using the approved baseline mapping: %s", exc)
            async with httpx.AsyncClient(timeout=180) as client:
                for checked in checked_provider_inputs:
                    # Resolve the saved catalog and refresh its public prices.
                    quote_request = {
                            "toc": lab_toc,
                            "draft": True,
                            "assumptions": {
                                "cloud_provider": checked["cloud_provider"],
                                "cloud_region": checked["cloud_region"],
                                "hours_per_day": lab_hours_per_day,
                                "participant_count": participant_count,
                                "sample_quote": sample_quote,
                                "local_costs_status": req.get("local_costs_status"),
                                "license_costs_status": req.get("license_costs_status"),
                                "lab_support_per_participant": req.get("lab_support_per_participant"),
                                "clahan_margin_percent": 30,
                                "client_lab_markup_percent": 30,
                            "include_default_hour_options": False,
                            "lab_day_mapping": lab_mappings.get(checked["cloud_provider"]),
                            "egress_gb": 0,
                            "build_minutes": 0,
                            "monitoring_gb": 0,
                                # The document service resolves the saved catalog.
                                "pricing_selections": {},
                            },
                        }
                    lab_quote_requests.append(quote_request)
                    lab_response = await _post_with_local_fallback(
                        client, f"{DOC_SVC}/api/v1/documents/excel/toc/lab-cost", json=quote_request)
                    pricing_status = lab_response.headers.get("X-Lab-Cost-Pricing-Status", "")
                    if lab_response.status_code == 200 and lab_response.content:
                        quote_expiries.append(current_quote_expiry(lab_response.headers))
                        lab_cost_attachments.append((checked["cloud_provider"], lab_response.content))
                    else:
                        lab_error = (lab_response.text[:1000] or
                                     f"Unverified pricing status: {pricing_status or 'missing'}")
                        logger.error("Lab-cost workbook generation failed: %s", lab_error)
                        break
        except Exception:
            logger.exception("Failed to generate lab-cost workbook for client handoff")
            if confirmed_handoff:
                lab_error = lab_error or "lab-cost workbook unavailable"
                lab_cost_attachments = []
                requested_providers = []
    if wants_lab_cost and lab_cost_attachments and len(lab_cost_attachments) == len(requested_providers):
        # Keep an already client-ready one-cloud workbook intact. Flattening it
        # into the combined layout exposed collapsed technical sections.
        if len(lab_cost_attachments) == 1:
            lab_cost_content = lab_cost_attachments[0][1]
        else:
            async with httpx.AsyncClient(timeout=180) as client:
                combined = await _post_with_local_fallback(client,
                    f"{DOC_SVC}/api/v1/documents/excel/toc/lab-cost/combine",
                    json={"estimates": [
                        {"provider": provider, "content_base64": base64.b64encode(content).decode()}
                        for provider, content in lab_cost_attachments
                    ]})
            if combined.status_code != 200 or not combined.content:
                if not confirmed_handoff:
                    raise HTTPException(502, 'Could not prepare the combined lab estimate')
                lab_error = "combined lab estimate unavailable"
                lab_cost_content = b""
            else:
                lab_cost_content = combined.content
        if lab_cost_content:
            attachments.append({
                "filename": f"{technology} - Lab Cost Estimate.xlsx",
                "content_base64": base64.b64encode(lab_cost_content).decode(),
                "subtype": "vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            })
        else:
            lab_cost_attachments = []
            lab_error = lab_error or "lab-cost workbook unavailable"
    # A proposal that explicitly needs the workbook still retries the whole
    # package. A confirmed handoff keeps the profile, availability, and slots
    # and records that the workbook could not be built.
    elif wants_lab_cost and not confirmed_handoff:
        raise HTTPException(502, "Could not prepare the required lab workbook; client handoff was not sent")
    elif confirmed_handoff and wants_lab_cost:
        lab_cost_attachments = []
        lab_error = lab_error or "lab-cost workbook unavailable"

    trainer_details = _requested_trainer_details_for_client(
        req,
        trainer,
        profile_attached=bool(profile_pdf),
        toc_attached=bool(toc_attachment or client_toc_attachments),
        client_toc_supplied=client_toc_supplied,
    )
    trainer_details_section = f"Trainer details shared for your review:\n{trainer_details}\n\n" if trainer_details else ""
    if provisional_one_day:
        trainer_details_section += "The agenda and lab estimate use a provisional one-day scope. Final training duration and dates are pending.\n\n"
    training_summary = _client_training_summary(req)
    training_summary_section = f"Training details:\n{training_summary}\n\n" if training_summary else ""
    proposal_commercial_section = _proposal_client_commercial_section(req, trainer)
    lab_cost_note = ""
    lab_workbook_unavailable = bool(confirmed_handoff and wants_lab_cost and not lab_cost_attachments)
    if lab_workbook_unavailable:
        lab_error = lab_error or "lab-cost workbook unavailable"
        logger.warning("Confirmed client handoff continuing without the lab-cost workbook: %s", lab_error)
    toc_note = "" if confirmed_handoff else (
        "The training ToC is attached for your review together with the trainer profile and interview slots.\n\n"
    )
    availability_text = _clean(
        trainer.get("availability")
        or trainer.get("available_dates")
        or trainer.get("availability_text")
    )
    availability_note = f"Trainer availability:\n{availability_text}\n\n" if confirmed_handoff and availability_text else ""
    if wants_lab_cost and lab_cost_attachments:
        participant_label = "participant" if participant_count == 1 else "participants"
        assumption_note = (
            f"This estimate uses {lab_hours_per_day:g} lab-access hours per day for "
            f"{participant_count} {participant_label}. "
        )
        revision_note = "We will update it if the participant count or lab hours change. "
        lab_cost_note = (
            ("The lab-cost estimate is attached. It follows the ToC you shared. " if client_toc_supplied else "The lab-cost estimate is attached. ")
            + ("This is a one-day sample because the participant count is pending. " if sample_quote else "")
            + assumption_note
            + revision_note
            + "\n\n"
        )

    subject = f"Interview Slots - {technology}"
    spoken_client = client_name if client_name and str(client_name).lower() not in {"client", "team"} else ""
    client_greeting = f"Hi {spoken_client}," if spoken_client else "Hi,"
    body = (
        f"{client_greeting}\n\n"
        f"We have received the requested trainer details for the shortlisted {technology} trainer.\n\n"
        f"{training_summary_section}"
        f"{trainer_details_section}"
        f"{availability_note}"
        f"{proposal_commercial_section}"
        f"{toc_note}"
        "Available slots:\n"
        f"{formatted_slots_text}\n\n"
        f"{lab_cost_note}"
        "Please confirm one slot, and we will send the meeting invite.\n\n"
        "Thanks,\nAnnapurna U.\nClahan Technologies"
    )

    email_payload: Dict[str, Any] = {
        "to": client_email,
        "subject": subject,
        "body": body,
        "mail_type": "client_slots",
        "requirement_id": payload.requirement_id,
        "trainer_id": payload.trainer_id,
        "trainer_name": trainer_name,

        # AI on rewrites this handoff from the verified facts, the same way
        # later pipeline mail is rewritten. AI off keeps this confirmed body.
        # A missing model key fails only that AI call inside email-service.
        "ai_generate": await get_generation_mode() == "ai",
        "ai_context": {
            "workflow": "client_handoff",
            "batch_type": "proposal" if _is_proposal_requirement(req) else "confirmed",
            "requirement_id": payload.requirement_id,
            "client_name": client_name,
            "trainer_name": trainer_name,
            "trainer_evidence": _clean(trainer_details)[:4000],
            "technology": technology,
            "client_company": _clean(req.get("client_company") or req.get("company_name")),
            "client_industry": _clean(req.get("client_industry") or req.get("client_domain")),
            "client_business_context": _clean(
                req.get("client_business_context") or req.get("company_context")
                or req.get("company_profile") or req.get("business_context")
            )[:2000],
            "client_goals": _clean(req.get("client_goals"))[:1200],
            "business_challenges": _clean(req.get("business_challenges"))[:1200],
            "client_scope": _clean(
                req.get("client_requirement_text") or req.get("requirement_source_text")
                or req.get("scope_text") or req.get("client_notes")
            )[:4000],
            "requested_topics": list(dict.fromkeys(
                _as_list(req.get("required_skills")) + _as_list(req.get("requested_topics"))
                + _as_list(req.get("topics")) + _as_list(req.get("custom_topics"))
            )),
            "personalization_rule": (
                "Connect the attached trainer using only trainer_evidence, and connect the ToC and verified lab estimate, "
                "to the client's explicit domain, goals and scope. "
                "Use only stated company context. Do not claim unverified company systems, outcomes, or business problems. "
                "Do not change slot details, prices, assumptions, attachment claims, or any workflow status."
            ),
            "available_slots": slots_text,
            "trainer_availability": availability_text,
            "toc_attached": bool(toc_attachment or client_toc_attachments),
            "lab_cost_attached": bool(lab_cost_attachments),
            "lab_cost_unavailable": lab_workbook_unavailable,
            "lab_cost_unavailable_reason": lab_error if lab_workbook_unavailable else "",
            "lab_hours_per_day": lab_hours_per_day,
            "participant_count": participant_count,
            "lab_defaults_used": lab_defaults_used,
            "profile_source": profile_selection.get("source"),
            "profile_requirement_score": profile_selection.get("score"),
            "attachment_names": [str(item.get("filename") or "") for item in attachments],
        },
    }
    # This is the final persistent duplicate guard for the client
    # handoff.  The inbox may process the same trainer reply more
    # than once after a retry or refresh; email-service stores this
    # key uniquely, so only one physical handoff email is delivered.
    handoff_key = (
        f"client-handoff:{payload.requirement_id}:"
        f"{payload.trainer_id or _email_address(trainer.get('email') or trainer.get('trainer_email'))}:"
        f"{_email_address(client_email)}"
    )
    if existing_is_incomplete:
        handoff_key += ":complete-retry"
    email_payload["idempotency_key"] = handoff_key
    if attachments:
        email_payload["attachments"] = attachments

    from app.handoff import save_package, deliver_approved_package
    package = await save_package(db, {
        "_id": package_key(payload.requirement_id, payload.trainer_id),
        "package_id": f"PKG-{uuid.uuid4().hex}",
        "requirement_id": payload.requirement_id,
        "trainer_id": payload.trainer_id,
        "status": "approved",
        "created_at": datetime.utcnow(),
        "approved_at": datetime.utcnow(),
        "slot_text": slots_text,
        "lab_quote_requests": lab_quote_requests,
        "lab_quote_valid_until": min(quote_expiries) if quote_expiries else None,
        "profile_source": profile_selection.get("source"),
        "profile_requirement_score": profile_selection.get("score"),
        "email_payload": email_payload,
    })
    return await deliver_approved_package(db, package)


class ApproveHandoffRequest(BaseModel):
    package_id: str


@router.get("/handoff/{requirement_id}/{trainer_id}")
async def review_client_handoff(requirement_id: str, trainer_id: str, db=Depends(get_db)):
    from app.handoff import package_key
    package = await db["client_handoff_packages"].find_one({"_id": package_key(requirement_id, trainer_id)})
    if not package:
        raise HTTPException(404, "Client package has not been prepared yet")
    # Explicit projection keeps internal delivery fields and credentials private.
    mail = package["email_payload"]
    attachment_names = [str(item.get("filename") or "") for item in mail.get("attachments", [])]
    return {
        "package_id": package["package_id"], "status": package["status"],
        "created_at": package["created_at"], "approved_at": package.get("approved_at"),
        "to": mail["to"], "subject": mail["subject"], "body": mail["body"],
        "attachments": mail.get("attachments", []), "slot_text": package["slot_text"],
        "lab_cost_requested": bool((mail.get("ai_context") or {}).get("lab_cost_attached")),
        "lab_cost_attached": any("lab" in name.lower() and "cost" in name.lower() for name in attachment_names),
        "last_error": package.get("last_error", ""), "retry_after": package.get("retry_after"),
    }


@router.post("/handoff/{requirement_id}/{trainer_id}/approve")
async def approve_client_handoff(requirement_id: str, trainer_id: str, payload: ApproveHandoffRequest,
                                 db=Depends(get_db)):
    from app.handoff import package_key, deliver_approved_package
    key = package_key(requirement_id, trainer_id)
    package = await db["client_handoff_packages"].find_one({"_id": key})
    if not package or package["package_id"] != payload.package_id:
        raise HTTPException(409, "Package changed. Review the current version before approving")
    requirement = await get_requirement(requirement_id)
    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}) or {}
    if not any(t.get("trainer_id") == trainer_id for t in shortlist.get("top_trainers", [])):
        raise HTTPException(409, "Trainer is no longer shortlisted")
    if _email_address(requirement.get("client_email")) != _email_address(package["email_payload"]["to"]):
        raise HTTPException(409, "Client recipient changed. Rebuild and review the package")
    await db["client_handoff_packages"].update_one(
        {"_id": key, "package_id": payload.package_id, "status": "pending_approval"},
        {"$set": {"status": "approved", "approved_at": datetime.utcnow()}},
    )
    package = await db["client_handoff_packages"].find_one({"_id": key})
    if not package or package["package_id"] != payload.package_id:
        raise HTTPException(409, "Package changed. Review the current version before approving")
    return await deliver_approved_package(db, package)


@router.post("/handoff/{requirement_id}/{trainer_id}/rebuild")
async def rebuild_client_handoff(requirement_id: str, trainer_id: str, payload: ApproveHandoffRequest,
                                 db=Depends(get_db)):
    from app.handoff import package_key
    deleted = await db["client_handoff_packages"].delete_one({
        "_id": package_key(requirement_id, trainer_id), "package_id": payload.package_id,
        "status": "pending_approval",
    })
    if not deleted.deleted_count:
        raise HTTPException(409, "Only the current unapproved package can be rebuilt")
    return await send_client_slots(SendClientSlotsRequest(requirement_id=requirement_id, trainer_id=trainer_id), db)


async def refresh_handoff_lab_attachment(db, package):
    from shared.lab_cost_inputs import current_quote_expiry
    quotes = package.get("lab_quote_requests")
    if not quotes:
        raise HTTPException(422, "Rebuild this legacy handoff to price its original agenda with current rates.")
    estimates = []
    deadlines = []
    async with httpx.AsyncClient(timeout=180) as client:
        for quote in quotes:
            response = await _post_with_local_fallback(
                client, f"{DOC_SVC}/api/v1/documents/excel/toc/lab-cost", json=quote)
            response.raise_for_status()
            deadlines.append(current_quote_expiry(response.headers))
            estimates.append({"provider": quote["assumptions"]["cloud_provider"],
                              "content_base64": base64.b64encode(response.content).decode()})
        if len(estimates) > 1:
            response = await _post_with_local_fallback(client, f"{DOC_SVC}/api/v1/documents/excel/toc/lab-cost/combine",
                                                       json={"estimates": estimates})
            response.raise_for_status()
        if not response.content:
            raise ValueError("The refreshed lab workbook was empty")
    content = base64.b64encode(response.content).decode()
    mail = dict(package["email_payload"])
    mail["attachments"] = [{**item, "content_base64": content} if "lab cost" in item["filename"].lower()
                           else item for item in mail["attachments"]]
    changes = {"email_payload": mail, "lab_quote_valid_until": min(deadlines)}
    await db["client_handoff_packages"].update_one(
        {"_id": package["_id"], "package_id": package["package_id"], "status": "approved"}, {"$set": changes})
    return {**package, **changes}


async def _deliver_client_handoff(package, db):
    # Only called by the durable delivery service after checking approval.
    if package.get("status") != "approved":
        raise HTTPException(409, "Package approval is required")
    email_payload = dict(package["email_payload"])
    requirement = await get_requirement(package["requirement_id"])
    if requires_issuer_check(requirement):
        raise HTTPException(422, "The client requested credential verification. Confirm authenticity with the issuing organization before sharing.")
    labels = requested_documents(requirement)
    if labels:
        shortlist = await db["shortlists"].find_one({"requirement_id": package["requirement_id"]}) or {}
        trainer = next((entry for entry in shortlist.get("top_trainers", []) if entry.get("trainer_id") == package["trainer_id"]), {})
        evidence = await _requested_trainer_evidence(db, package["requirement_id"], trainer, labels, _clean(trainer.get("name") or trainer.get("trainer_name")))
        if len(evidence) != len(labels) or any(item not in email_payload.get("attachments", []) for item in evidence):
            raise HTTPException(422, "Rebuild the handoff with the requested documents matching this trainer.")
    # Keep the dashboard's AI wording choice through approved delivery. The
    # AI writer receives the verified scope and is constrained to wording only;
    # package attachments, slots, pricing, and workflow state stay frozen.
    # Keep credentials out of stored/reviewed packages. Use current settings.
    email_payload["smtp_config"] = await get_admin_settings_section("emailCfg")
    payload = SendClientSlotsRequest(requirement_id=package["requirement_id"], trainer_id=package["trainer_id"])
    client_email = email_payload["to"]
    slots_text = package["slot_text"]
    slot_count = 3
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(f"{EMAIL_SVC}/api/v1/email/send", json=email_payload)
            response.raise_for_status()
            sent_payload = response.json()
            if sent_payload.get("already_in_progress"):
                # The email service has atomically claimed this handoff.  Do
                # not mark the shortlist delivered until that worker confirms
                # the physical send. The inbox retry will re-check it.
                raise HTTPException(
                    409,
                    detail={
                        "message": "Client handoff delivery is already in progress",
                        "retry_after": (datetime.utcnow() + timedelta(minutes=1)).isoformat() + "Z",
                    },
                )
            if sent_payload.get("success") is not True or not _clean(sent_payload.get("email_id")):
                raise RuntimeError(
                    _clean(sent_payload.get("error") or sent_payload.get("detail"))
                    or "Email service did not confirm client handoff delivery"
                )
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        response = exc.response
        try:
            upstream_detail: Any = response.json()
        except Exception:
            upstream_detail = response.text[:1000]
        logger.warning(
            "Client handoff email service failed requirement=%s trainer=%s status=%s detail=%s",
            payload.requirement_id,
            payload.trainer_id,
            response.status_code,
            upstream_detail,
        )
        if response.status_code == 429:
            raise HTTPException(
                429,
                detail={
                    "message": "Client handoff is waiting for the email provider retry window",
                    "upstream_detail": upstream_detail,
                },
            ) from exc
        raise HTTPException(
            502,
            detail={
                "message": "Client handoff email service failed",
                "upstream_status": response.status_code,
                "upstream_detail": upstream_detail,
            },
        ) from exc
    except Exception as exc:
        logger.exception(
            "Client handoff preparation failed requirement=%s trainer=%s",
            payload.requirement_id,
            payload.trainer_id,
        )
        raise HTTPException(502, str(exc)) from exc

    now = datetime.utcnow()
    await db["shortlists"].update_one(
        {"requirement_id": payload.requirement_id, "top_trainers.trainer_id": payload.trainer_id},
        {"$set": {
            "top_trainers.$.client_slots_sent": True,
            "top_trainers.$.client_slots_sent_at": now,
            "top_trainers.$.client_slots_email_id": sent_payload.get("email_id", ""),
            "top_trainers.$.slot_status": "sent_to_client",
            "top_trainers.$.slot_reply_text": slots_text,
            "top_trainers.$.client_slot_error": "",
            "top_trainers.$.client_handoff_error_detail": "",
            "top_trainers.$.client_handoff_retry_after": None,
            "top_trainers.$.last_mail_error": "",
            "top_trainers.$.updated_at": now,
            "pipeline_summary.status": "in_progress",
            "pipeline_summary.matching_status": "completed",
            "pipeline_summary.current_stage": "client_handoff_sent",
            "pipeline_summary.client_handoff_completed": True,
            "updated_at": now,
        }},
    )

    return {
        "success": True,
        "email_id": sent_payload.get("email_id"),
        "sent_to": client_email,
        "slots_count": slot_count,
        "slot_text": slots_text,
    }


async def _selected_logistics_record(db, requirement_id: str, trainer_id: str, payload: PostSelectionLogisticsRequest):
    requirement = await get_requirement(requirement_id)
    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    selected_id = _clean(requirement.get("selected_trainer_id") or shortlist.get("selected_trainer_id"))
    if selected_id != trainer_id:
        raise HTTPException(409, "Post-interview logistics can only be managed for the selected trainer.")
    trainer = next((item for item in shortlist.get("top_trainers") or [] if _clean(item.get("trainer_id")) == trainer_id), None)
    if not trainer:
        raise HTTPException(404, "Selected trainer was not found on this shortlist.")
    delivery_mode = _clean(payload.delivery_mode or requirement.get("delivery_mode") or requirement.get("mode")).lower()
    if not any(term in delivery_mode for term in ("offline", "classroom", "onsite", "in-person", "in person")):
        raise HTTPException(409, "Travel coordination is only available for an offline or onsite requirement.")
    maps_url = _clean(payload.venue_maps_url)
    if maps_url and not re.match(r"^https://(?:(?:www|maps)\.)?google\.(?:com|co\.in)/maps(?:/|\?|$)", maps_url, flags=re.IGNORECASE):
        raise HTTPException(422, "Venue link must be a Google Maps URL.")
    now = datetime.utcnow()
    logistics = {
        key: _clean(value)[:1200]
        for key, value in payload.model_dump().items()
    }
    logistics.update({
        "delivery_mode": "offline",
        "status": _clean((trainer.get("post_interview_logistics") or {}).get("status")) or "details_needed",
        "updated_at": now,
    })
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {"top_trainers.$.post_interview_logistics": logistics, "top_trainers.$.updated_at": now, "updated_at": now}},
    )
    await update_requirement_finance_status(requirement_id, {
        "post_interview_logistics": {
            **logistics,
            "trainer_id": trainer_id,
            "trainer_name": _clean(trainer.get("name") or trainer.get("trainer_name")),
        },
    })
    return requirement, trainer, logistics


@router.patch("/logistics/{requirement_id}/{trainer_id}")
async def save_post_selection_logistics(
    requirement_id: str,
    trainer_id: str,
    payload: PostSelectionLogisticsRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    requirement, trainer, logistics = await _selected_logistics_record(db, requirement_id, trainer_id, payload)
    return {"success": True, "requirement_id": requirement_id, "trainer_id": trainer_id, "logistics": logistics}


def _client_authorized_clahan_booking(value: Any) -> bool:
    """Accept only a clear instruction to Clahan to arrange the travel/stay."""
    text = _clean(value).lower()
    if not text:
        return False
    book_words = r"(?:book|arrange|reserve|organise|organize|handle)"
    clahan = r"(?:clahan|clahan technologies)"
    return bool(
        re.search(rf"{clahan}.{{0,100}}{book_words}", text)
        or re.search(rf"{book_words}.{{0,100}}{clahan}", text)
    )


def _offline_delivery(requirement: Dict[str, Any], logistics: Dict[str, Any]) -> bool:
    delivery_mode = _clean(
        logistics.get("delivery_mode") or requirement.get("delivery_mode") or requirement.get("mode")
    ).lower()
    return any(term in delivery_mode for term in ("offline", "classroom", "onsite", "in-person", "in person"))


async def _travel_booking_context(db, requirement_id: str, trainer_id: str):
    """Load only the selected trainer and the client-confirmed logistics record."""
    requirement = await get_requirement(requirement_id)
    shortlist = await db["shortlists"].find_one({"requirement_id": requirement_id}, {"_id": 0}) or {}
    selected_id = _clean(requirement.get("selected_trainer_id") or shortlist.get("selected_trainer_id"))
    if selected_id != trainer_id:
        raise HTTPException(409, "Travel booking can only be created for the selected trainer.")
    trainer = next((item for item in shortlist.get("top_trainers") or [] if _clean(item.get("trainer_id")) == trainer_id), None)
    if not trainer:
        raise HTTPException(404, "Selected trainer was not found on this shortlist.")
    trainer_logistics = trainer.get("post_interview_logistics") or {}
    requirement_logistics = requirement.get("post_interview_logistics") or {}
    logistics = {**requirement_logistics, **trainer_logistics}
    if not _offline_delivery(requirement, logistics):
        raise HTTPException(409, "Travel booking is only available for an offline or onsite requirement.")
    venue = _clean(logistics.get("client_confirmed_venue"))
    maps_url = _clean(logistics.get("client_confirmed_maps_url"))
    travel_terms = _clean(logistics.get("client_confirmed_travel_terms"))
    if not (venue and maps_url and travel_terms):
        raise HTTPException(409, "Client-confirmed venue, Google Maps pin, and travel/stay terms are required before booking.")
    if not re.match(r"^https://(?:(?:www|maps)\.)?google\.(?:com|co\.in)/maps(?:/|\?|$)", maps_url, flags=re.IGNORECASE):
        raise HTTPException(422, "The client-confirmed venue link must be a Google Maps URL.")
    return requirement, trainer, logistics


@router.post("/logistics/{requirement_id}/{trainer_id}/booking-task")
async def create_travel_booking_task(
    requirement_id: str,
    trainer_id: str,
    payload: CreateTravelBookingTaskRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Queue, but never execute, client-authorized travel or hotel purchasing."""
    if not (payload.ticket_required or payload.hotel_required):
        raise HTTPException(422, "Select ticket and/or hotel before creating a booking task.")
    requirement, trainer, logistics = await _travel_booking_context(db, requirement_id, trainer_id)
    confirmed_terms = _clean(logistics.get("client_confirmed_travel_terms"))
    authorization = _clean(payload.client_authorization_text)
    if not (_client_authorized_clahan_booking(authorization) and _client_authorized_clahan_booking(confirmed_terms)):
        raise HTTPException(422, "A verified client reply must explicitly say that Clahan will arrange or book the travel/stay.")
    now = datetime.utcnow()
    task = {
        "booking_task_id": f"TB-{uuid.uuid4().hex[:12].upper()}",
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": _clean(trainer.get("name") or trainer.get("trainer_name")),
        "trainer_email": _email_address(trainer.get("email") or trainer.get("trainer_email")),
        "client_name": _clean(requirement.get("client_name") or requirement.get("client_company")),
        "client_email": _email_address(requirement.get("client_email") or requirement.get("requester_email")),
        "status": "awaiting_finance_approval",
        "ticket_required": payload.ticket_required,
        "hotel_required": payload.hotel_required,
        "preferred_ticket_option": _clean(payload.preferred_ticket_option)[:1200],
        "preferred_hotel_option": _clean(payload.preferred_hotel_option)[:1200],
        "venue_address": _clean(logistics.get("client_confirmed_venue"))[:1200],
        "venue_maps_url": _clean(logistics.get("client_confirmed_maps_url"))[:1200],
        "training_dates": _clean(logistics.get("training_dates") or requirement.get("training_dates")),
        "trainer_origin": _clean(logistics.get("trainer_origin")),
        "client_travel_terms": confirmed_terms[:5000],
        "client_authorization_text": authorization[:5000],
        "authorization_source": _clean(payload.authorization_source)[:200],
        "final_purchase_requires_confirmation": True,
        "created_at": now,
        "updated_at": now,
    }
    stored_task, created = await create_booking_task(task)
    if not stored_task:
        raise HTTPException(502, "Travel service did not return the created booking task")
    task = stored_task
    if not created:
        return {"success": True, "already_exists": True, "booking_task": task}
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {
            "top_trainers.$.post_interview_logistics.booking_task_id": task["booking_task_id"],
            "top_trainers.$.post_interview_logistics.booking_status": task["status"],
            "top_trainers.$.post_interview_logistics.booking_authorized_by_client": True,
            "top_trainers.$.updated_at": now,
            "updated_at": now,
        }},
    )
    return {"success": True, "booking_task": task, "message": "Client authorization was recorded. Use the Amadeus sandbox flow; live purchases are blocked."}


@router.post("/logistics/{requirement_id}/{trainer_id}/booking-task/{booking_task_id}/approve")
async def approve_travel_booking_task(
    requirement_id: str,
    trainer_id: str,
    booking_task_id: str,
    payload: ApproveTravelBookingTaskRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Finance review records approval; it never dispatches a live booking work order."""
    approver = _clean(payload.approved_by)
    if not approver:
        raise HTTPException(422, "Finance approver name is required.")
    task = await get_booking_task(booking_task_id)
    if task.get("requirement_id") != requirement_id or task.get("trainer_id") != trainer_id:
        task = {}
    if not task:
        raise HTTPException(404, "Travel booking task was not found.")
    if _clean(task.get("status")) != "awaiting_finance_approval":
        raise HTTPException(409, "Only a task awaiting finance approval can be made ready to book.")
    now = datetime.utcnow()
    update = {
        "status": "ready_to_book", "finance_approved_by": approver[:200],
        "finance_approval_note": _clean(payload.approval_note)[:2000],
        "finance_approved_at": now, "updated_at": now,
    }
    update.update({
        "booking_agent_status": "live_booking_blocked",
        "booking_agent_email": "",
        "booking_agent_email_id": "",
        "booking_agent_error": "Production purchase integration is not enabled; use sandbox only.",
    })
    await update_booking_task(booking_task_id, update)
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {"top_trainers.$.post_interview_logistics.booking_status": "ready_to_book", "top_trainers.$.updated_at": now, "updated_at": now}},
    )
    return {
        "success": True, "booking_task_id": booking_task_id, "status": "ready_to_book",
        "booking_agent": {"status": "live_booking_blocked"},
        "message": "Finance approval recorded. Live booking dispatch is blocked; only Amadeus sandbox reservations are available.",
    }


@router.post("/logistics/{requirement_id}/{trainer_id}/booking-task/{booking_task_id}/record-booking")
async def record_travel_booking_result(
    requirement_id: str,
    trainer_id: str,
    booking_task_id: str,
    payload: RecordTravelBookingResultRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Store an agent's manual booking evidence and route actuals to finance review."""
    reference = _clean(payload.booking_reference)
    recorded_by = _clean(payload.recorded_by)
    if not reference or not recorded_by:
        raise HTTPException(422, "Booking reference and the staff member recording it are required.")
    ticket_cost = float(payload.ticket_actual_cost_inr or 0)
    hotel_cost = float(payload.hotel_actual_cost_inr or 0)
    if ticket_cost < 0 or hotel_cost < 0:
        raise HTTPException(422, "Actual booking costs cannot be negative.")
    task = await get_booking_task(booking_task_id)
    if task.get("requirement_id") != requirement_id or task.get("trainer_id") != trainer_id:
        task = {}
    if not task:
        raise HTTPException(404, "Travel booking task was not found.")
    if _clean(task.get("status")) != "ready_to_book":
        raise HTTPException(409, "Only a finance-approved travel task can be recorded as booked.")
    if task.get("ticket_required") and ticket_cost <= 0:
        raise HTTPException(422, "Enter the actual ticket cost for this ticket booking.")
    if task.get("hotel_required") and hotel_cost <= 0:
        raise HTTPException(422, "Enter the actual hotel cost for this hotel booking.")
    now = datetime.utcnow()
    actual_total = ticket_cost + hotel_cost
    update = {
        "status": "booked_pending_cost_review",
        "booking_reference": reference[:300],
        "ticket_actual_cost_inr": ticket_cost,
        "hotel_actual_cost_inr": hotel_cost,
        "actual_total_cost_inr": actual_total,
        "receipt_url": _clean(payload.receipt_url)[:2000],
        "ticket_or_hotel_document_url": _clean(payload.ticket_or_hotel_document_url)[:2000],
        "itinerary_summary": _clean(payload.itinerary_summary)[:5000],
        "recorded_by": recorded_by[:200],
        "recorded_at": now,
        "updated_at": now,
    }
    await update_booking_task(booking_task_id, update)
    requirement = await get_requirement(requirement_id)
    offline_logistics = dict(requirement.get("offline_logistics") or {})
    actual_expenses = dict(offline_logistics.get("actual_expenses") or {})
    actual_expenses.update({"travel": ticket_cost, "accommodation": hotel_cost})
    offline_logistics.update({
        "actual_expenses": actual_expenses,
        "travel_booking_task_id": booking_task_id,
        "travel_booking_reference": reference[:300],
        "travel_booking_status": "booked_pending_cost_review",
    })
    await update_requirement_finance_status(requirement_id, {
        "offline_logistics.actual_expenses.travel": ticket_cost,
        "offline_logistics.actual_expenses.accommodation": hotel_cost,
        "offline_logistics.travel_booking_task_id": booking_task_id,
        "offline_logistics.travel_booking_reference": reference[:300],
        "offline_logistics.travel_booking_status": "booked_pending_cost_review",
    })
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {"top_trainers.$.post_interview_logistics.booking_status": "booked_pending_cost_review", "top_trainers.$.post_interview_logistics.booking_reference": reference[:300], "top_trainers.$.updated_at": now, "updated_at": now}},
    )
    return {"success": True, "booking_task_id": booking_task_id, "status": "booked_pending_cost_review", "actual_total_cost_inr": actual_total, "message": "Booking evidence saved. Finance must review the actual cost before it is invoiced."}


async def _send_post_selection_logistics_email(
    *, requirement_id: str, trainer_id: str, recipient: str, recipient_name: str,
    subject: str, body: str, mail_type: str,
) -> Dict[str, Any]:
    if not _email_address(recipient):
        raise HTTPException(422, "A valid email address is required for this logistics request.")
    request_body = {
        "to": _email_address(recipient),
        "subject": subject,
        "body": body,
        "mail_type": mail_type,
        "requirement_id": requirement_id,
        "trainer_id": trainer_id,
        "trainer_name": recipient_name,
        "idempotency_key": f"{mail_type}:{requirement_id}:{trainer_id}:{uuid.uuid4().hex}",
    }
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(f"{EMAIL_SVC}/api/v1/email/send", json=request_body)
    if response.status_code >= 400:
        raise HTTPException(502, f"Could not send logistics email: {response.text[:300]}")
    result = response.json() or {}
    if result.get("success") is not True:
        raise HTTPException(502, _clean(result.get("error") or "Email delivery was not confirmed."))
    return result


@router.post("/logistics/{requirement_id}/{trainer_id}/request-trainer")
async def request_selected_trainer_logistics(
    requirement_id: str,
    trainer_id: str,
    payload: PostSelectionLogisticsRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    requirement, trainer, logistics = await _selected_logistics_record(db, requirement_id, trainer_id, payload)
    open_query = await db["trainer_logistics_queries"].find_one({
        "requirement_id": requirement_id, "trainer_id": trainer_id,
        "query_type": "post_selection_trainer_logistics", "status": "trainer_asked",
    }, {"_id": 0, "query_id": 1})
    if open_query:
        raise HTTPException(409, "The trainer logistics request is already open; wait for the trainer's reply.")
    trainer_email = _email_address(trainer.get("email") or trainer.get("trainer_email"))
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name")) or "Trainer"
    technology = _clean(requirement.get("technology_needed") or requirement.get("technology") or "training")
    date_text = _clean(logistics.get("training_dates") or requirement.get("training_dates") or requirement.get("timeline_start"))
    venue = _clean(logistics.get("venue_address") or requirement.get("location"))
    map_line = f"\nGoogle Maps venue: {logistics['venue_maps_url']}" if logistics.get("venue_maps_url") else ""
    body = (
        f"Hi {trainer_name},\n\nYou have been selected after the interview for the {technology} training. "
        "Please confirm whether you can attend this offline venue and share your travel plan before anything is booked.\n\n"
        f"Training venue: {venue or 'Client to confirm'}{map_line}\n"
        f"Training dates: {date_text or 'To be confirmed'}\n\n"
        "Please reply with your starting city, the maximum distance you can travel without an overnight stay, "
        "your preferred option (train, flight, or bus), an estimated round-trip ticket cost, whether you need a hotel, "
        "and your expected stay cost. Please do not purchase tickets or hotel reservations until Clahan confirms the client-approved budget and itinerary.\n\n"
        "Regards,\nClahan Technologies"
    )
    subject = f"Offline Training Travel and Stay Confirmation - {technology} [{requirement_id}]"
    sent = await _send_post_selection_logistics_email(
        requirement_id=requirement_id, trainer_id=trainer_id, recipient=trainer_email,
        recipient_name=trainer_name, subject=subject, body=body, mail_type="trainer_post_selection_logistics",
    )
    now = datetime.utcnow()
    query_id = f"LQ-{uuid.uuid4().hex[:10].upper()}"
    await db["trainer_logistics_queries"].insert_one({
        "query_id": query_id, "query_type": "post_selection_trainer_logistics",
        "requirement_id": requirement_id, "trainer_id": trainer_id,
        "trainer_name": trainer_name, "trainer_email": trainer_email,
        "client_email": _email_address(requirement.get("client_email") or requirement.get("requester_email")),
        "clarification_subject": subject, "clarification_message_id": sent.get("email_id", ""),
        "logistics_snapshot": logistics, "status": "trainer_asked", "created_at": now, "updated_at": now,
    })
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {"top_trainers.$.post_interview_logistics.trainer_request_status": "sent", "top_trainers.$.post_interview_logistics.trainer_request_email_id": sent.get("email_id", ""), "top_trainers.$.post_interview_logistics.trainer_requested_at": now, "top_trainers.$.post_interview_logistics.trainer_query_id": query_id}},
    )
    return {"success": True, "email_id": sent.get("email_id"), "sent_to": trainer_email}


@router.post("/logistics/{requirement_id}/{trainer_id}/request-client")
async def request_client_logistics_confirmation(
    requirement_id: str,
    trainer_id: str,
    payload: PostSelectionLogisticsRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    requirement, trainer, logistics = await _selected_logistics_record(db, requirement_id, trainer_id, payload)
    open_query = await db["trainer_logistics_queries"].find_one({
        "requirement_id": requirement_id, "trainer_id": trainer_id,
        "query_type": "post_selection_logistics", "status": "client_asked",
    }, {"_id": 0, "query_id": 1})
    if open_query:
        raise HTTPException(409, "The client logistics request is already open; wait for the client's reply.")
    client_email = _email_address(requirement.get("client_email") or requirement.get("requester_email"))
    client_name = _clean(requirement.get("client_name") or requirement.get("client_company")) or "Client Team"
    trainer_name = _clean(trainer.get("name") or trainer.get("trainer_name")) or "Selected trainer"
    technology = _clean(requirement.get("technology_needed") or requirement.get("technology") or "training")
    venue = _clean(logistics.get("venue_address") or requirement.get("location"))
    map_line = f"\nGoogle Maps venue: {logistics['venue_maps_url']}" if logistics.get("venue_maps_url") else ""
    body = (
        f"Dear {client_name},\n\nFollowing the interview, {trainer_name} has been selected for the offline {technology} training. "
        "Before we finalize the trainer's arrangements, please confirm the training address, dates, and Google Maps pin.\n\n"
        f"Current venue on record: {venue or 'Not provided'}{map_line}\n\n"
        "Please also let us know what accommodation will be available for the trainer. If you would like Clahan to arrange it, just let us know.\n\n"
        "If any travel or accommodation has already been booked, please attach the booking details.\n\n"
        "We will share the confirmed venue and accommodation details with the selected trainer.\n\n"
        "Regards,\nClahan Technologies"
    )
    subject = f"Confirm Offline Venue and Trainer Travel - {technology} [{requirement_id}]"
    sent = await _send_post_selection_logistics_email(
        requirement_id=requirement_id, trainer_id=trainer_id, recipient=client_email,
        recipient_name=client_name, subject=subject, body=body, mail_type="client_post_selection_logistics",
    )
    now = datetime.utcnow()
    query_id = f"LQ-{uuid.uuid4().hex[:10].upper()}"
    await db["trainer_logistics_queries"].insert_one({
        "query_id": query_id, "query_type": "post_selection_logistics",
        "requirement_id": requirement_id, "trainer_id": trainer_id,
        "trainer_name": trainer_name, "trainer_email": _email_address(trainer.get("email") or trainer.get("trainer_email")),
        "client_email": client_email, "clarification_subject": subject,
        "clarification_message_id": sent.get("email_id", ""),
        "trainer_question": "Post-interview offline venue, travel, stay, and booking confirmation.",
        "logistics_snapshot": logistics, "status": "client_asked", "created_at": now, "updated_at": now,
    })
    await db["shortlists"].update_one(
        {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
        {"$set": {"top_trainers.$.post_interview_logistics.client_request_status": "sent", "top_trainers.$.post_interview_logistics.client_request_email_id": sent.get("email_id", ""), "top_trainers.$.post_interview_logistics.client_requested_at": now, "top_trainers.$.post_interview_logistics.query_id": query_id}},
    )
    return {"success": True, "email_id": sent.get("email_id"), "sent_to": client_email, "query_id": query_id}
