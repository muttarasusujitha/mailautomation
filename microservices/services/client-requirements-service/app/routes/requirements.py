import re
import hmac
import uuid
import logging
import httpx
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from motor.motor_asyncio import AsyncIOMotorDatabase
from bson import ObjectId
from datetime import datetime

from shared.database.service import get_db
from shared.generation_mode import application_ai_enabled
from shared.trainer_availability import (
    company_identity,
)
from app.config import get_settings
from app.clients.finance import purchase_order_for_requirement, update_purchase_order
from app.clients.email import (
    client_commercial_evidence,
    mark_requirement_source_deleted,
    retry_client_handoff_emails,
)
from app.clients.trainer import (
    approve_trainer_profile,
    delete_requirement_trainer_state,
    get_shortlist,
    select_shortlist_trainer,
    sync_trainer_availability,
)

router = APIRouter()
logger = logging.getLogger(__name__)


def _require_internal_token(token: str | None) -> None:
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(401, "Valid internal service token required")


@router.get("/internal/client-portal/{user_id}/requests")
async def internal_client_portal_requests(
    user_id: str,
    limit: int = Query(default=500, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    projection = {
        "_id": 0, "requirement_id": 1, "title": 1, "domain": 1, "technology_needed": 1,
        "duration_days": 1, "timeline_start": 1, "delivery_mode": 1, "created_at": 1,
        "client_selection_status": 1, "client_portal_stage": 1, "client_portal_stage_note": 1,
        "client_portal_stage_updated_at": 1,
    }
    items = await db["requirements"].find(
        {"client_portal_user_id": user_id}, projection
    ).sort("created_at", -1).limit(limit).to_list(length=limit)
    return {"items": items}


@router.post("/internal/client-portal/{user_id}/requests", status_code=201)
async def internal_create_client_portal_request(
    user_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    if str(payload.get("client_portal_user_id") or "") != user_id:
        raise HTTPException(403, "Client request owner does not match the authenticated portal account")
    return await create_requirement(payload, db)


@router.patch("/internal/client-portal/{user_id}/profile")
async def internal_update_client_portal_profile(
    user_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    updates = {key: payload[key] for key in ("client_name", "client_company", "client_phone") if key in payload}
    if not updates:
        raise HTTPException(422, "No client profile fields were supplied")
    updates["updated_at"] = datetime.utcnow()
    result = await db["requirements"].update_many({"client_portal_user_id": user_id}, {"$set": updates})
    return {"success": True, "updated": result.modified_count}


@router.patch("/internal/client-portal/requests/{requirement_id}/stage")
async def internal_update_client_request_stage(
    requirement_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    stage = str(payload.get("stage") or "").strip().lower()
    if stage not in {"received", "matching", "team_review", "client_review", "confirmed", "closed"}:
        raise HTTPException(422, "Choose a valid client tracking stage")
    now = datetime.utcnow()
    result = await db["requirements"].update_one(
        {"requirement_id": requirement_id, "client_portal_source": True},
        {"$set": {
            "client_portal_stage": stage,
            "client_portal_stage_note": str(payload.get("note") or "").strip(),
            "client_portal_stage_updated_at": now,
            "client_portal_stage_updated_by": str(payload.get("updated_by") or ""),
            "updated_at": now,
        }},
    )
    if not result.matched_count:
        raise HTTPException(404, "Client portal request not found")
    request = await db["requirements"].find_one(
        {"requirement_id": requirement_id}, {"_id": 0, "client_portal_user_id": 1}
    ) or {}
    return {"success": True, "stage": stage, "updated_at": now, **request}


EXCLUDED_TRAINER_STATUSES = {"interested", "confirmed", "declined"}
PIPELINE_VERSION = "trainer-match-microservice-v1"


@router.get("/internal/by-id/{requirement_id}")
async def internal_requirement_by_id(
    requirement_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    document = await db.requirements.find_one(_requirement_query(requirement_id), {"_id": 0})
    return {"requirement": document or {}}


@router.get("/internal/by-source-email/{email_id}")
async def internal_requirement_by_source_email(
    email_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    document = await db.requirements.find_one(
        {"metadata.source_email_id": email_id}, {"_id": 0}, sort=[("created_at", -1)],
    )
    return {"requirement": document or {}}


@router.get("/internal/reply-match")
async def internal_requirement_reply_match(
    client_email: str = Query(..., min_length=3, max_length=320),
    technology: str = Query(..., min_length=1, max_length=240),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    query = {
        "client_email": {"$regex": f"^{re.escape(client_email)}$", "$options": "i"},
        "technology_needed": {"$regex": f"^{re.escape(technology)}$", "$options": "i"},
        "status": {"$nin": ["closed", "completed", "cancelled", "canceled", "inactive", "deleted"]},
    }
    document = await db.requirements.find_one(query, {"_id": 0}, sort=[("created_at", -1)])
    return {"requirement": document or {}}


@router.get("/internal/deleted-identity")
async def internal_deleted_requirement_identity(
    requirement_id: str = "",
    source_email_id: str = "",
    gmail_message_id: str = "",
    gmail_thread_id: str = "",
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    clauses = []
    if requirement_id:
        clauses.append({"requirement_id": requirement_id})
    if source_email_id:
        clauses.append({"source_email_id": source_email_id})
    if gmail_message_id:
        clauses.extend([
            {"gmail_message_id": gmail_message_id},
            {"latest_gmail_message_id": gmail_message_id},
            {"thread_message_ids": gmail_message_id},
        ])
    if gmail_thread_id:
        clauses.append({"gmail_thread_id": gmail_thread_id})
    if not clauses:
        raise HTTPException(422, "At least one deleted-requirement identity is required")
    document = await db["deleted_requirements"].find_one(
        {"$or": clauses}, {"_id": 0, "requirement_id": 1, "source_email_id": 1, "client_email": 1, "deleted_at": 1},
    )
    return {"deleted_requirement": document or {}}


@router.post("/internal/deleted-identity/restore-source")
async def internal_restore_deleted_source_identity(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    source_email_id = str(payload.get("source_email_id") or "").strip()
    if not source_email_id:
        raise HTTPException(422, "source_email_id is required")
    result = await db["deleted_requirements"].delete_many({"source_email_id": source_email_id})
    return {"removed": result.deleted_count}


@router.get("/internal/agent-candidates")
async def internal_agent_requirement_candidates(
    limit: int = Query(default=25, ge=1, le=100),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return bounded requirement fields used by agent decision planning."""
    _require_internal_token(x_internal_service_token)
    projection = {
        "_id": 0, "requirement_id": 1, "budget": 1, "client_budget": 1,
        "budget_total": 1, "training_dates": 1, "preferred_dates": 1,
        "updated_at": 1,
    }
    rows = await db.requirements.find({}, projection).sort("updated_at", -1).limit(limit).to_list(length=limit)
    return {"requirements": rows}


@router.get("/internal/archive-candidates")
async def internal_requirement_archive_candidates(
    after_id: str = Query(default="", max_length=40),
    limit: int = Query(default=100, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return a bounded source snapshot to the scheduler's S3 archive job."""
    _require_internal_token(x_internal_service_token)
    query: Dict[str, Any] = {}
    if after_id:
        try:
            query["_id"] = {"$gt": ObjectId(after_id)}
        except Exception as exc:
            raise HTTPException(422, "after_id must be a Mongo object ID") from exc
    fields = (
        "requirement_id", "title", "description", "subject", "source_email_id",
        "client_requirement_text", "requirement_source_text", "client_request", "original_body",
        "domain", "technology_needed", "required_skills", "preferred_skills", "required_certifications",
        "topics", "custom_topics", "scope_text", "scope_of_work", "requested_deliverables",
        "requested_details", "toc_requested", "training_approach", "client_company", "client_name",
        "client_email", "client_business_context", "client_goals", "business_challenges",
        "duration_days", "duration_hours", "duration_text", "training_dates", "timeline_start",
        "timeline_end", "timing", "delivery_mode", "mode", "preferred_location", "audience_level",
        "participant_count", "lab_hours_per_day", "min_experience_years",
        "budget_total", "budget_per_day", "budget_currency", "training_commercial_amount",
    )
    projection = {"_id": 1, **{field: 1 for field in fields}, "metadata.original_body": 1}
    rows = await db.requirements.find(query, projection).sort("_id", 1).limit(limit).to_list(length=limit)
    return {"items": [
        {"record_id": str(row["_id"]), "document": jsonable_encoder(row, custom_encoder={ObjectId: str})}
        for row in rows
    ]}


@router.get("/internal/by-client-email")
async def internal_requirement_by_client_email(
    email: str = Query(..., min_length=3, max_length=320),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    document = await db.requirements.find_one(
        {"client_email": {"$regex": f"^{re.escape(email.strip())}$", "$options": "i"}},
        {"_id": 0, "requirement_id": 1, "selected_trainer_id": 1},
        sort=[("updated_at", -1)],
    )
    return {"requirement": document or {}}


@router.get("/internal/selected-trainer-ids")
async def internal_selected_trainer_ids(
    exclude_requirement_id: str = Query(default="", max_length=120),
    trainer_id: str = Query(default="", max_length=120),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    query: Dict[str, Any] = {"selected_trainer_id": trainer_id} if trainer_id else {
        "selected_trainer_id": {"$exists": True, "$nin": [None, ""]}
    }
    if exclude_requirement_id:
        query["requirement_id"] = {"$ne": exclude_requirement_id}
    rows = await db.requirements.find(
        query, {"_id": 0, "requirement_id": 1, "selected_trainer_id": 1, "status": 1,
                "training_dates": 1, "preferred_dates": 1, "dates": 1, "timeline_start": 1, "timeline_end": 1}
    ).to_list(10000)
    return {"requirements": rows}


@router.post("/internal/by-ids")
async def internal_requirements_by_ids(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    raw_ids = payload.get("requirement_ids") if isinstance(payload, dict) else None
    if not isinstance(raw_ids, list) or len(raw_ids) > 200:
        raise HTTPException(422, "requirement_ids must be a list of at most 200 IDs")
    ids = list(dict.fromkeys(
        str(value).strip() for value in raw_ids if isinstance(value, str) and value.strip()
    ))
    if len(ids) != len(raw_ids):
        raise HTTPException(422, "Every requirement ID must be a non-empty string")
    documents = await db.requirements.find(
        {"requirement_id": {"$in": ids}}, {"_id": 0}
    ).limit(200).to_list(200)
    return {"requirements": {str(item.get("requirement_id")): item for item in documents}}


@router.get("/internal/export")
async def internal_export_requirements(
    limit: int = Query(default=500, ge=1, le=1000),
    status: str | None = Query(default=None, max_length=80),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    query: Dict[str, Any] = {"status": status} if status else {}
    items = await db.requirements.find(query, {"_id": 0}).sort("created_at", -1).limit(limit).to_list(limit)
    return {"items": items}


@router.get("/internal/learning-portal/options")
async def internal_learning_portal_options(
    limit: int = Query(default=500, ge=1, le=500),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return client-owned requirements that LMS may associate with courses."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    projection = {
        "_id": 0, "requirement_id": 1, "title": 1, "domain": 1, "client_company": 1,
        "client_name": 1, "client_email": 1, "timeline_start": 1, "created_at": 1,
        "client_portal_user_id": 1,
    }
    items = await db["requirements"].find(
        {"client_portal_user_id": {"$exists": True, "$nin": [None, ""]}}, projection
    ).sort("created_at", -1).limit(limit).to_list(length=limit)
    return {"items": items}


@router.get("/internal/learning-portal/options/{requirement_id}")
async def internal_learning_portal_option(
    requirement_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return only the client fields LMS stores when creating a course link."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    projection = {
        "_id": 0, "requirement_id": 1, "title": 1, "client_portal_user_id": 1,
        "client_company": 1, "client_name": 1, "client_email": 1,
    }
    document = await db.requirements.find_one(
        {"requirement_id": requirement_id, "client_portal_user_id": {"$exists": True, "$nin": [None, ""]}},
        projection,
    )
    return {"requirement": document or {}}


@router.get("/internal/by-client-email")
async def internal_requirement_by_client_email(
    email: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return the latest requirement for email-reply grounding."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    normalized_email = str(email or "").strip().lower()
    if not normalized_email or len(normalized_email) > 320 or "@" not in normalized_email:
        raise HTTPException(422, "A valid client email is required")
    document = await db.requirements.find_one(
        {"client_email": {"$regex": "^" + re.escape(normalized_email) + "$", "$options": "i"}},
        {"_id": 0},
        sort=[("updated_at", -1), ("created_at", -1)],
    )
    return {"requirement": document or {}}


@router.get("/internal/pipeline")
async def internal_pipeline_requirements(
    status: Optional[str] = None,
    pipeline: Optional[str] = None,
    skip: int = Query(default=0, ge=0, le=1000000),
    limit: int = Query(default=20, ge=1, le=200),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    query: Dict[str, Any] = {"status": status} if status else {"status": {"$nin": ["closed", "fulfilled", "cancelled"]}}
    flow = str(pipeline or "").strip().lower()
    if flow in {"proposal", "shortlist", "confirmed", "shortlist1"}:
        flow = "proposal" if flow in {"proposal", "shortlist"} else "confirmed"
        target = "shortlist" if flow == "proposal" else "shortlist1"
        missing = {"$in": [None, ""]}
        query["$or"] = [
            {"batch_flow": {"$regex": flow, "$options": "i"}},
            {"batch_flow": missing, "batch_type": {"$regex": flow, "$options": "i"}},
            {"batch_flow": missing, "batch_type": missing, "requirement_type": {"$regex": flow, "$options": "i"}},
            {
                "batch_flow": missing,
                "batch_type": missing,
                "requirement_type": missing,
                "$or": [{"pipeline_page": target}, {"pipeline_target": target}],
            },
        ]
    total = await db.requirements.count_documents(query)
    items = await db.requirements.find(query, {"_id": 0}).sort("created_at", -1).skip(skip).limit(limit).to_list(limit)
    return {"items": items, "total": total}


@router.get("/internal/dashboard-summary")
async def internal_dashboard_summary(
    since: Optional[datetime] = None,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    requirement_pipeline = [{"$group": {"_id": "$status", "count": {"$sum": 1}}}]
    by_status = {
        str(item.get("_id") or "unknown"): int(item.get("count") or 0)
        async for item in db.requirements.aggregate(requirement_pipeline)
    }
    result = {
        "customers_total": await db.customers.count_documents({}),
        "requirements_total": await db.requirements.count_documents({}),
        "requirements_active": await db.requirements.count_documents({"status": "active"}),
        "requirements_pending": await db.requirements.count_documents({"status": "pending"}),
        "requirements_selected": await db.requirements.count_documents({
            "selected_trainer_id": {"$exists": True, "$nin": ["", None]},
        }),
        "requirements_by_status": by_status,
    }
    if since is not None:
        result["customers_since"] = await db.customers.count_documents({"created_at": {"$gte": since}})
        result["requirements_since"] = await db.requirements.count_documents({"created_at": {"$gte": since}})
        result["confirmed_trainers_since"] = await db.requirements.count_documents({
            "status": "confirmed", "created_at": {"$gte": since},
        })
    return result


@router.get("/internal/dashboard-analytics")
async def internal_dashboard_analytics(
    start_at: datetime,
    end_at: datetime,
    requirement_ids: List[str] = Query(default=[]),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Minimal requirement-owned data for dashboard charts and status totals."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    requirements = db.requirements
    analytics_query: Dict[str, Any] = {"$or": [
        {"created_at": {"$gte": start_at, "$lte": end_at}},
        {"updated_at": {"$gte": start_at, "$lte": end_at}},
    ]}
    if requirement_ids:
        analytics_query["$or"].append({"requirement_id": {"$in": requirement_ids[:1000]}})
    created = await requirements.find(
        analytics_query,
        {"_id": 0, "requirement_id": 1, "created_at": 1, "updated_at": 1, "status": 1,
         "technology_needed": 1, "domain": 1, "title": 1},
    ).to_list(10000)
    status_pipeline = [{"$group": {"_id": "$status", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}]
    by_status = {
        str(row.get("_id") or "unknown"): int(row.get("count") or 0)
        async for row in requirements.aggregate(status_pipeline)
    }
    open_query = {"$or": [
        {"status": {"$in": ["active", "open", "pending", "in_progress"]}},
        {"status": {"$exists": False}}, {"status": None}, {"status": ""},
    ]}
    closed_query = {"$or": [
        {"status": {"$in": ["closed", "fulfilled", "completed", "cancelled"]}},
        {"client_po_status": {"$in": ["received", "invoice_generated", "invoice_sent"]}},
        {"invoice_status": {"$in": ["generated", "sent"]}}, {"client_po_requested": True},
    ]}
    month = datetime.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return {
        "items": created,
        "by_status": by_status,
        "total_open": await requirements.count_documents(open_query),
        "total_closed": await requirements.count_documents(closed_query),
        "created_this_month": await requirements.count_documents({"created_at": {"$gte": month}}),
    }


@router.patch("/internal/by-id/{requirement_id}/finance-status")
async def internal_update_requirement_finance_status(
    requirement_id: str,
    updates: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    allowed = {
        "invoice_status", "invoice_id", "invoice_number", "client_po_status", "po_id",
        "lab_invoice_status", "trainer_po_approval_status", "trainer_po_id", "updated_at",
        "client_po_requested", "client_po_requested_at", "po_request_status", "po_requested_at",
        "batch_confirmed", "client_po_received", "invoice_sent", "status", "pipeline_status",
        "total_matched", "top_count", "interview_status", "interview_completed_at",
        "cloud_regions", "cloud_region", "post_interview_logistics", "offline_logistics",
    }
    if not updates or set(updates) - allowed:
        raise HTTPException(422, "Requirement finance update contains unsupported fields")
    updates = dict(updates)
    for field in ("batch_confirmed", "client_po_received", "invoice_sent"):
        if field in updates and not isinstance(updates[field], bool):
            raise HTTPException(422, f"{field} must be a boolean")
    for field in ("status", "pipeline_status"):
        if field in updates and updates[field] not in {"completed", "in_progress", "pending", "confirmed"}:
            raise HTTPException(422, f"Unsupported {field} value")
    updates["updated_at"] = datetime.utcnow()
    result = await db.requirements.update_one(_requirement_query(requirement_id), {"$set": updates})
    if not result.matched_count:
        raise HTTPException(404, "Requirement not found")
    return {"updated": True, "requirement_id": requirement_id}


@router.patch("/internal/by-id/{requirement_id}/email-workflow-state")
async def internal_update_requirement_email_workflow_state(
    requirement_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Apply allowlisted email-workflow state in the requirement owner service."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    updates = payload.get("set")
    conditions = payload.get("only_if") or {}
    not_equal = payload.get("not_equal") or {}
    allowed = {
        "selected_trainer_id", "selected_trainer_name", "selection_status", "status",
        "availability_reservation_status", "availability_reserved_dates", "client_po_requested",
        "client_po_requested_at", "client_po_received", "client_po_received_at", "client_po_status",
        "invoice_status", "invoice_id", "invoice_number", "po_id", "lab_invoice_status",
        "offline_coordination_status", "offline_coordination_task_id", "trainer_po_approval_status",
        "commercial_breakdown", "commercial_split_error", "cloud_provider", "participant_count",
        "lab_hours_per_day", "lab_cost_requested", "lab_cost_status", "updated_at",
        "location", "training_dates", "duration_text",
        "title", "technology_needed", "technology", "domain", "required_skills", "mode",
        "preferred_location", "audience_level", "experience_required", "total_sessions",
        "duration_per_session", "hours_per_session", "total_training_hours", "duration_days",
        "duration_hours", "timing", "preferred_dates", "timeline_start", "timeline_end",
        "delivery_mode", "training_mode", "training_time", "session_timing", "travel_policy",
        "travel_arrangement", "travel_reimbursement", "accommodation_policy", "stay_details",
        "food_policy", "meal_arrangement", "food_reimbursement", "local_transport_policy",
        "budget_total", "budget_per_day", "budget_min", "budget_max", "budget_range", "budget_currency",
        "hands_on_lab", "total_lab_duration_hours", "explicit_lab_cost_requested",
        "lab_required_tools_requested", "lab_delivery_preference", "trainer_cv_approval_requested",
        "requirement_items", "client_domain", "client_industry", "client_business_context",
        "company_context", "company_profile", "business_context", "client_goals", "business_challenges",
        "topics", "custom_topics", "client_name", "client_company", "client_email",
        "requirement_source_text", "client_requirement_text", "requested_details", "clahan_managed_details",
        "toc_requested", "toc_action", "batch_flow", "batch_type", "requirement_type", "training_status",
        "pipeline_target", "pipeline_page", "budget", "pending_training_schedule", "availability_conflict_detail",
        "agent_commercial_findings",
    }
    def valid_key(key: Any) -> bool:
        if not isinstance(key, str) or len(key) > 120:
            return False
        if key in allowed or key in {
                "offline_logistics.client_confirmed_at", "offline_logistics.actual_expenses",
                "offline_logistics.whatsapp_group_invite_link", "offline_logistics.completed_at",
                "offline_logistics.whatsapp_group_requested",
        }:
            return True
        parts = key.split(".")
        return (
            len(parts) == 3
            and parts[0] == "offline_logistics"
            and parts[1] in {"answers", "owners"}
            and parts[2].replace("_", "").replace("-", "").isalnum()
        )
    if (not isinstance(updates, dict) or not updates or any(not valid_key(key) for key in updates)
            or not isinstance(conditions, dict) or any(not isinstance(key, str) or key not in allowed for key in conditions)
            or not isinstance(not_equal, dict) or any(not isinstance(key, str) or key not in allowed for key in not_equal)
            or any(isinstance(value, (dict, list)) for value in [*conditions.values(), *not_equal.values()])
            or len(str(payload)) > 24_000):
        raise HTTPException(422, "Email workflow update contains unsupported fields")
    result = await db.requirements.update_one(
        {**_requirement_query(requirement_id), **conditions, **{key: {"$ne": value} for key, value in not_equal.items()}},
        {"$set": {**updates, "updated_at": datetime.utcnow()}},
    )
    if not result.matched_count:
        exists = await db.requirements.find_one(_requirement_query(requirement_id), {"_id": 1})
        if not exists:
            raise HTTPException(404, "Requirement not found")
    return {"updated": bool(result.matched_count), "requirement_id": requirement_id}


@router.patch("/internal/by-id/{requirement_id}/trainer-slots")
async def internal_update_requirement_trainer_slots(
    requirement_id: str,
    updates: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    allowed = {"trainer_slots_received", "trainer_slots_count", "status"}
    if not updates or set(updates) - allowed:
        raise HTTPException(422, "Trainer slot update contains unsupported fields")
    if "trainer_slots_received" in updates and not isinstance(updates["trainer_slots_received"], bool):
        raise HTTPException(422, "trainer_slots_received must be a boolean")
    if "trainer_slots_count" in updates and (
        not isinstance(updates["trainer_slots_count"], int) or updates["trainer_slots_count"] < 0
    ):
        raise HTTPException(422, "trainer_slots_count must be a non-negative integer")
    if "status" in updates and updates["status"] != "slots_awaiting_confirmation":
        raise HTTPException(422, "Unsupported trainer slot status")
    updates = {**updates, "updated_at": datetime.utcnow()}
    result = await db.requirements.update_one(_requirement_query(requirement_id), {"$set": updates})
    if not result.matched_count:
        raise HTTPException(404, "Requirement not found")
    return {"updated": True, "requirement_id": requirement_id}


@router.patch("/internal/by-id/{requirement_id}/whatsapp-group")
async def internal_update_requirement_whatsapp_group(
    requirement_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    scope = payload.get("scope")
    if scope not in {"offline_logistics", "training"} or set(payload) - {"scope", "status", "group_id", "invite_link"}:
        raise HTTPException(422, "WhatsApp group update contains unsupported fields")
    prefix = "offline_logistics.whatsapp_group" if scope == "offline_logistics" else "whatsapp_training_group"
    updates = {f"{prefix}_status" if scope == "offline_logistics" else f"{prefix}.status": payload.get("status", "")}
    if scope == "offline_logistics":
        updates = {"offline_logistics.whatsapp_group_status": payload.get("status", "")}
        if "invite_link" in payload:
            updates["offline_logistics.whatsapp_group_invite_link"] = payload["invite_link"]
    else:
        if "group_id" in payload:
            updates["whatsapp_training_group.group_id"] = payload["group_id"]
        if "invite_link" in payload:
            updates["whatsapp_training_group.invite_link"] = payload["invite_link"]
        updates["whatsapp_training_group.updated_at"] = datetime.utcnow()
    updates["updated_at"] = datetime.utcnow()
    result = await db.requirements.update_one(_requirement_query(requirement_id), {"$set": updates})
    if not result.matched_count:
        raise HTTPException(404, "Requirement not found")
    return {"updated": True, "requirement_id": requirement_id}


def _public_doc(doc: Optional[dict]) -> Optional[dict]:
    if not doc:
        return None
    public = dict(doc)
    if "_id" in public:
        public["_id"] = str(public["_id"])
        public.setdefault("id", public["_id"])
    # The classifier/manual form sets batch_flow explicitly.  Treat that as
    # authoritative; pipeline_page is a routing cache and may be stale on
    # records created before the two fields were kept in sync.
    flow_value = _clean(
        public.get("batch_flow") or public.get("batch_type") or public.get("requirement_type")
    ).lower()
    if "proposal" in flow_value:
        public["batch_flow"] = "proposal"
        public["batch_type"] = "proposal"
        public["requirement_type"] = "proposal_batch"
        public["pipeline_target"] = "shortlist"
        public["pipeline_page"] = "shortlist"
    elif "confirmed" in flow_value:
        public["batch_flow"] = "confirmed"
        public["batch_type"] = "confirmed"
        public["requirement_type"] = "confirmed_batch"
        public["pipeline_target"] = "shortlist1"
        public["pipeline_page"] = "shortlist1"
    elif _has_explicit_proposal_intent(public):
        public["batch_flow"] = "proposal"
        public["batch_type"] = "proposal"
        public["requirement_type"] = "proposal_batch"
        public["pipeline_target"] = "shortlist"
        public["pipeline_page"] = "shortlist"
    else:
        pipeline_page = _clean(public.get("pipeline_page") or public.get("pipeline_target")).lower()
        if pipeline_page == "shortlist":
            public["batch_flow"] = "proposal"
            public["batch_type"] = "proposal"
            public["requirement_type"] = "proposal_batch"
            public["pipeline_target"] = "shortlist"
            public["pipeline_page"] = "shortlist"
        elif pipeline_page == "shortlist1":
            public["batch_flow"] = "confirmed"
            public["batch_type"] = "confirmed"
            public["requirement_type"] = "confirmed_batch"
            public["pipeline_target"] = "shortlist1"
            public["pipeline_page"] = "shortlist1"
    return public


def _requirement_query(req_id: str) -> dict:
    clauses: List[dict] = [{"requirement_id": req_id}]
    if ObjectId.is_valid(req_id):
        clauses.append({"_id": ObjectId(req_id)})
    return {"$or": clauses}


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _has_explicit_proposal_intent(data: Dict[str, Any]) -> bool:
    """Recognize client requests for profiles/quotes even when routing fields conflict."""
    metadata = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    intent = " ".join(_clean(value) for value in (
        data.get("client_requirement_text"), data.get("client_request"),
        data.get("original_body"), data.get("subject"), metadata.get("original_body"),
        metadata.get("original_subject"),
    )).lower()
    if any(signal in intent for signal in (
        "confirmed training", "training confirmed", "program confirmation",
        "purchase order", "purchase order no", "po no", "po number",
    )):
        return False
    # Avoid treating ordinary confirmed-batch requests for a proposed ToC or
    # trainer CV as proposal enquiries. Only explicit commercial/proposal
    # language is strong enough to classify a batch without a flow value.
    return any(signal in intent for signal in (
        "proposal batch", "proposal requirement", "request for proposal",
        "prepare a proposal", "share a proposal", "send a proposal",
        "quotation", "request a quote", "share a quote", "send a quote",
        "trainer options", "suitable trainer",
    ))


def _has_confirmed_requirement_value(value: Any) -> bool:
    """Ignore inbox placeholders when deciding whether a batch is confirmed."""
    text = _clean(value).lower().strip(" .,:;-")
    if not text:
        return False
    placeholders = {
        "tbd", "to be decided", "to be confirmed", "not confirmed", "pending",
        "pending confirmation", "awaiting confirmation", "not finalized", "not finalised",
        "to be finalized", "to be finalised", "flexible", "not shared", "not provided",
        "not available", "n/a", "na", "-",
    }
    return text not in placeholders and not bool(re.fullmatch(
        r"(?:to be|awaiting|pending)\s+(?:confirmed|confirmation|finali[sz]ed|decided|shared|provided)",
        text,
    ))


def _amounts_from_text(value: Any) -> List[int]:
    text = str(value or "")
    if not text:
        return []
    amounts: List[int] = []
    patterns = [
        r"(?:inr|rs\.?|₹)\s*([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?",
        r"\b(?:commercials?|rates?|charges?|fees?|cost|budget|quote|quoted)\b\D{0,80}([0-9][0-9,]*(?:\.\d+)?)\s*(k|thousand|lakh|lakhs)?",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            try:
                amount = float(str(match.group(1)).replace(",", ""))
            except (TypeError, ValueError):
                continue
            suffix = str(match.group(2) or "").lower()
            if suffix in {"k", "thousand"}:
                amount *= 1000
            elif suffix in {"lakh", "lakhs"}:
                amount *= 100000
            if amount > 0:
                amounts.append(int(round(amount)))
    return amounts


async def _latest_client_commercial(
    db: AsyncIOMotorDatabase,
    req_id: str,
    trainer_id: str = "",
) -> Any:
    # Confirmed client requirements often carry the approved commercial in
    # the original intake, before any separate commercial email exists.
    requirement_doc = await db["requirements"].find_one(
        {"requirement_id": req_id},
        {"_id": 0, "training_commercial": 1, "training_commercial_amount": 1,
         "client_budget": 1, "budget_total": 1, "budget_per_day": 1,
         "commercials": 1, "commercial": 1, "requirement_source_text": 1},
    ) or {}
    for key in ("training_commercial_amount", "training_commercial", "client_budget", "budget_total", "budget_per_day", "commercials", "commercial"):
        value = requirement_doc.get(key)
        if isinstance(value, (int, float)) and value >= 1000:
            return value
        amounts = _amounts_from_text(value)
        valid_amounts = [amount for amount in amounts if amount >= 1000]
        if valid_amounts:
            return max(valid_amounts)
    source_amounts = _amounts_from_text(requirement_doc.get("requirement_source_text"))
    valid_source_amounts = [amount for amount in source_amounts if amount >= 1000]
    if valid_source_amounts:
        return max(valid_source_amounts)
    shortlist = await get_shortlist(req_id)
    selected_trainer: Dict[str, Any] = {}
    for trainer in (shortlist or {}).get("top_trainers", []):
        if trainer_id and str(trainer.get("trainer_id") or "") == str(trainer_id):
            selected_trainer = trainer
            break
        if not selected_trainer and trainer.get("pipeline_status") in {"selected", "toc_requested", "toc_received_pending", "training_confirmed"}:
            selected_trainer = trainer
    for key in (
        "client_commercial_rate",
        "client_rate",
        "approved_client_rate",
        "approved_rate",
        "client_budget",
        "client_commercial",
        "commercial_amount",
        "commercial_rate",
        "day_rate",
        "rate",
        "commercials",
        "commercial",
        "commercial_details",
        "commercial_text",
    ):
        value = selected_trainer.get(key)
        if isinstance(value, (int, float)) and value >= 1000:
            return value
        amounts = _amounts_from_text(value)
        valid_amounts = [amount for amount in amounts if amount >= 1000]
        if valid_amounts:
            return max(valid_amounts)

    logs = await client_commercial_evidence(req_id, trainer_id)
    for log in logs:
        amounts = _amounts_from_text(
            "\n".join(str(log.get(key) or "") for key in ("subject", "body", "body_snippet"))
        )
        valid_amounts = [amount for amount in amounts if amount >= 1000]
        if valid_amounts:
            return max(valid_amounts)
    return None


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


def _money_from_fields(source: Dict[str, Any], keys: List[str], default: float = 0.0) -> float:
    for key in keys:
        value = source.get(key)
        if isinstance(value, (int, float)) and value > 0:
            return float(value)
        amounts = _amounts_from_text(value)
        if amounts:
            return float(max(amounts))
    return default


def _parse_month_date(value: Any) -> Optional[datetime]:
    text = _clean(value).replace(",", " ")
    match = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+([a-zA-Z]+)(?:\s+(\d{4}))?\b", text)
    if not match:
        return None
    months = {
        "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
        "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7,
        "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
        "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
    }
    month = months.get(match.group(2).lower())
    if not month:
        return None
    year = int(match.group(3) or datetime.utcnow().year)
    try:
        return datetime(year, month, int(match.group(1)))
    except ValueError:
        return None


def _date_range_days(requirement: Dict[str, Any]) -> float:
    for key in ("training_dates", "preferred_dates", "dates"):
        text = _clean(requirement.get(key))
        if not text:
            continue
        parts = re.split(r"\s+(?:to|-|through|till|until)\s+", text, maxsplit=1, flags=re.I)
        if len(parts) != 2:
            continue
        start = _parse_month_date(parts[0])
        end = _parse_month_date(parts[1])
        if start and end and end >= start:
            return float((end - start).days + 1)
    start = _parse_month_date(requirement.get("timeline_start") or requirement.get("start_date"))
    end = _parse_month_date(requirement.get("timeline_end") or requirement.get("end_date"))
    if start and end and end >= start:
        return float((end - start).days + 1)
    return 0.0


def _duration_days(requirement: Dict[str, Any]) -> float:
    from shared.requirement_duration import training_duration
    duration = training_duration(requirement)
    if duration.get("duration_days"):
        return duration["duration_days"]
    date_days = _date_range_days(requirement)
    return date_days if date_days > 0 else 1.0



def _client_budget(requirement: Dict[str, Any]) -> float:
    return _money_from_fields(
        requirement,
        [
            "budget_total",
            "client_budget",
            "budget",
            "approved_client_budget",
            "commercial_amount",
            "total_amount",
            "client_commercial",
        ],
    )


def _trainer_day_rate(trainer: Dict[str, Any], requirement: Dict[str, Any]) -> float:
    mode = _clean(requirement.get("mode") or requirement.get("delivery_mode")).lower()
    keys = [
        "trainer_day_rate",
        "day_rate",
        "rate_per_day",
        "per_day_rate",
        "commercial_rate",
        "commercial",
        "commercials",
        "rate",
    ]
    if "offline" in mode:
        keys = ["offline_rate", "offline_day_rate", *keys]
    elif "online" in mode:
        keys = ["online_rate", "online_day_rate", *keys]
    return _money_from_fields(trainer, keys)


def _build_commercial_option(
    model: str,
    client_revenue: float,
    trainer_cost: float,
    days: float,
    tds_rate: float,
    preferred: bool,
    reason: str,
    other_costs: float = 0.0,
    tds_base: Optional[float] = None,
    missing_trainer_commercial: bool = False,
) -> Optional[Dict[str, Any]]:
    if client_revenue <= 0:
        return None
    gross_profit = client_revenue - trainer_cost - other_costs
    margin = (gross_profit / client_revenue * 100) if client_revenue else 0.0
    taxable_amount = client_revenue if tds_base is None else tds_base
    tds = taxable_amount * (tds_rate / 100.0)
    return {
        "model": model,
        "client_revenue": round(client_revenue, 2),
        "trainer_cost": round(trainer_cost, 2),
        "other_applicable_costs": round(other_costs, 2),
        "tds_base_amount": round(taxable_amount, 2),
        "tds_rate_percent": round(tds_rate, 2),
        "tds": round(tds, 2),
        "net_amount_after_tds": round(taxable_amount - tds, 2),
        "clahan_gross_profit": round(gross_profit, 2),
        "profit_margin_percent": round(margin, 2),
        "duration_days": days,
        "preferred_by_duration": preferred,
        "valid": gross_profit >= 0 and not missing_trainer_commercial,
        "missing_trainer_commercial": missing_trainer_commercial,
        "reason": reason,
    }


def _commercial_options_for_trainer(requirement: Dict[str, Any], trainer: Dict[str, Any]) -> List[Dict[str, Any]]:
    from shared.commercial_policy import margin_percent, package_basis, proposal_offer
    days = _duration_days(requirement)
    budget = _client_budget(requirement)
    client_day_rate = (budget / days) if budget and days else 0.0
    tds_rate = _safe_float(requirement.get("tds_rate") if requirement.get("tds_rate") is not None else requirement.get("tds_percent"), 10.0)
    other_costs = _money_from_fields(requirement, ["other_costs", "applicable_costs", "travel_cost", "hospitality_cost"])
    # Client commercial is authoritative. Trainers do not quote a separate
    # rate: the platform allocates 70% to the trainer and 30% to Clahan.
    # Use totals for at least five days only below INR 12,000 per trainer day.
    margin = margin_percent(requirement)
    trainer_share = budget * (1 - margin / 100)
    is_proposal = "proposal" in str(requirement.get("batch_flow") or requirement.get("batch_type") or "").lower()
    if is_proposal:
        offer = proposal_offer(requirement, trainer)
        if not offer["days"]:
            return []
        days = offer["days"]
        trainer_share = offer["trainer_daily_rate"] * days
        budget = round(trainer_share / (1 - margin / 100), 2)
    use_total = package_basis(requirement, trainer_share / days if days else None)
    candidates = [_build_commercial_option(
        ("TOTAL" if use_total else "DAYWISE") + f"_{100-int(margin)}_{int(margin)}",
        budget,
        trainer_share,
        days,
        tds_rate,
        True,
        f"Clahan margin {margin:g}%; " + ("one engagement total." if use_total else "daily commercial basis."),
        other_costs,
        tds_base=trainer_share,
    )]
    valid_budget = []
    for option in [item for item in candidates if item]:
        client_limit = _client_budget(requirement)
        option["within_client_budget"] = not client_limit or option["client_revenue"] <= client_limit
        option["valid"] = option["valid"] and option["within_client_budget"]
        valid_budget.append(option)
    return valid_budget


def _recommend_option(options: List[Dict[str, Any]], target_margin: float) -> Dict[str, Any]:
    viable = [option for option in options if option.get("valid")]
    if not viable:
        return {}
    selected = max(
        viable,
        key=lambda option: (
            option.get("clahan_gross_profit", 0),
            option.get("profit_margin_percent", 0),
            1 if option.get("preferred_by_duration") else 0,
        ),
    )
    selected = dict(selected)
    selected["negotiation_required"] = selected.get("profit_margin_percent", 0) < target_margin
    selected["minimum_margin_percent"] = target_margin
    alternatives = [option for option in viable if option.get("model") != selected.get("model")]
    if alternatives:
        next_best = max(alternatives, key=lambda option: option.get("clahan_gross_profit", 0))
        selected["why_selected"] = (
            f"{selected.get('model')} is selected because its expected profit "
            f"INR {selected.get('clahan_gross_profit', 0):,.0f} is higher than "
            f"{next_best.get('model')} at INR {next_best.get('clahan_gross_profit', 0):,.0f}."
        )
    else:
        selected["why_selected"] = f"{selected.get('model')} is the only valid commercial option."
    return selected


def _norm(value: Any) -> str:
    if isinstance(value, list):
        value = " ".join(_clean(item) for item in value)
    elif isinstance(value, dict):
        value = " ".join(f"{key} {val}" for key, val in value.items())
    return re.sub(r"[^a-z0-9+#.]+", " ", _clean(value).lower()).strip()


def _tokens(value: Any) -> set[str]:
    return {token for token in _norm(value).split() if len(token) > 1}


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
        trainer.get("combined_text", "")[:8000] if isinstance(trainer.get("combined_text"), str) else "",
        trainer.get("resume", "")[:5000] if isinstance(trainer.get("resume"), str) else "",
    ]
    return _norm(parts)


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


def _quality(score: float) -> str:
    if score >= 80:
        return "excellent"
    if score >= 60:
        return "strong"
    if score >= 40:
        return "good"
    return "exploratory"


def _term_matches(terms: List[str], text: str) -> List[str]:
    matches: List[str] = []
    for term in terms:
        norm = _norm(term)
        if norm and f" {norm} " in f" {text} ":
            matches.append(term)
    return matches


def _score_trainer(trainer: Dict[str, Any], requirement: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    # Profile extraction is automated; matching does not wait on a review queue.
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
    preferred_certifications = _as_list(requirement.get("preferred_certifications"))
    required_terms = [term for term in [technology, *required_skills] if term]

    profile = _profile_text(trainer)
    from shared.trainer_certifications import certification_matches, trainer_certification_evidence
    certification_evidence = trainer_certification_evidence(trainer)
    matched_certifications = [
        cert for cert in required_certifications if certification_matches(cert, certification_evidence)
    ]
    matched_preferred_certifications = [
        cert for cert in preferred_certifications if certification_matches(cert, certification_evidence)
    ]
    certification_required = bool(requirement.get("certification_required"))
    if certification_required and not certification_evidence:
        return None
    category = _category_text(trainer)
    score = 0.0
    breakdown: Dict[str, Any] = {}

    technology_tokens = _tokens(technology)
    category_tokens = set(category.split())
    profile_tokens = set(profile.split())
    if technology:
        norm_technology = _norm(technology)
        if f" {norm_technology} " in f" {category} ":
            tech_score = 35.0
        elif f" {norm_technology} " in f" {profile} ":
            tech_score = 28.0
        else:
            overlap = len(technology_tokens & (category_tokens | profile_tokens)) / max(len(technology_tokens), 1)
            tech_score = 18.0 * overlap
        score += tech_score
        breakdown["technology"] = round(tech_score, 2)

    from shared.toc_quality import topic_is_covered
    required_matches = [skill for skill in required_skills if topic_is_covered(skill, profile)]
    if required_skills:
        skill_score = 25.0 * (len(required_matches) / max(len(required_skills), 1))
    elif not technology:
        skill_score = 8.0
    else:
        skill_score = 0.0
    preferred_matches = _term_matches(preferred_skills, profile)
    skill_score += min(8.0, 2.0 * len(preferred_matches))
    score += skill_score
    breakdown["skills"] = round(skill_score, 2)
    breakdown["matched_required_skills"] = required_matches
    breakdown["matched_preferred_skills"] = preferred_matches
    breakdown["matched_required_certifications"] = matched_certifications
    breakdown["matched_preferred_certifications"] = matched_preferred_certifications

    min_exp = _safe_float(requirement.get("min_experience_years"), 0.0)
    exp = _trainer_experience(trainer)
    if min_exp > 0 and exp < min_exp:
        return None
    # Treat the requested domain and every explicit required skill/topic as
    # eligibility gates. Rank only candidates who meet the stated experience
    # and scope; return fewer than five when fewer than five qualify.
    if technology and not topic_is_covered(technology, profile):
        return None
    if len(required_matches) != len(required_skills):
        return None
    if len(matched_certifications) != len(required_certifications):
        return None
    certification_preference_score = min(4.0, 2.0 * len(matched_preferred_certifications))
    score += certification_preference_score
    breakdown["preferred_certifications"] = certification_preference_score
    breakdown["certification_required"] = certification_required
    if min_exp > 0:
        exp_score = 15.0 if exp >= min_exp else 10.0 * (exp / max(min_exp, 1.0))
    else:
        exp_score = min(exp * 1.5, 15.0)
    score += exp_score
    breakdown["experience"] = round(exp_score, 2)

    preferred_location = _clean(requirement.get("preferred_location") or requirement.get("location"))
    trainer_location = _clean(trainer.get("location") or trainer.get("current_location") or trainer.get("base_location"))
    location_score = 0.0
    if preferred_location:
        from shared.trainer_location import locations_match
        if not locations_match(preferred_location, trainer_location):
            return None
        location_score = 10.0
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


def _normalise_requirement_payload(payload: Dict[str, Any], existing: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    data = dict(existing or {})
    data.update({k: v for k, v in payload.items() if v is not None})

    technology = _clean(
        data.get("technology_needed")
        or data.get("domain")
        or data.get("title")
        or data.get("job_title")
    )
    if not technology:
        raise HTTPException(400, "Technology / domain is required")

    data["technology_needed"] = technology
    data.setdefault("title", data.get("job_title") or f"{technology} Trainer")
    data.setdefault("domain", technology)
    data["required_skills"] = _as_list(data.get("required_skills") or data.get("skills") or [technology])
    data["preferred_skills"] = _as_list(data.get("preferred_skills"))
    data["required_certifications"] = _as_list(data.get("required_certifications"))
    data["preferred_certifications"] = _as_list(data.get("preferred_certifications"))
    data["certification_required"] = bool(data.get("certification_required", False))
    client_contact_name = _clean(data.get("client_contact_name") or data.get("client_name"))
    data["client_name"] = _clean(data.get("client_name") or data.get("client_company"))
    data["client_company"] = _clean(data.get("client_company") or data.get("client_name"))
    data["client_email"] = _clean(data.get("client_email"))
    supplied_company_id = _clean(payload.get("company_id")) if "company_id" in payload else ""
    data["company_id"] = company_identity(data["client_company"], data["client_email"], supplied_company_id)
    data["client_contact_name"] = client_contact_name
    data["client_contact_email"] = _clean(data.get("client_contact_email") or data["client_email"]).lower()
    data["client_phone"] = _clean(data.get("client_phone"))
    data["client_whatsapp"] = _clean(data.get("client_whatsapp"))
    data["timeline_start"] = _clean(data.get("timeline_start"))
    data["timeline_end"] = _clean(data.get("timeline_end"))
    data["timing"] = _clean(data.get("timing"))
    data["preferred_location"] = _clean(data.get("preferred_location") or data.get("location"))
    # Shortlist and Shortlist1 use the five highest ranked candidates.
    data["top_n"] = 5
    data["min_experience_years"] = _safe_int(data.get("min_experience_years"), 0)
    data["send_emails"] = bool(data.get("send_emails", False))
    source_text = " ".join(
        _clean(value)
        for value in (
            data.get("source"),
            data.get("pipeline"),
            data.get("pipeline_target"),
            data.get("requirement_source"),
            (data.get("metadata") or {}).get("source") if isinstance(data.get("metadata"), dict) else "",
        )
    ).lower()
    # The original client wording is the authoritative signal when an email
    # asks for a proposal but also happens to state a tentative duration or
    # participant count.  Those details must not turn a proposal into a
    # confirmed engagement.
    intent_text = " ".join(
        _clean(value)
        for value in (
            data.get("client_requirement_text"),
            data.get("client_request"),
            data.get("original_body"),
            data.get("subject"),
            (data.get("metadata") or {}).get("original_body") if isinstance(data.get("metadata"), dict) else "",
            (data.get("metadata") or {}).get("original_subject") if isinstance(data.get("metadata"), dict) else "",
        )
    ).lower()
    type_raw = _clean(data.get("requirement_type") or data.get("batch_type") or data.get("batch_flow")).lower()
    if "linkedin" in source_text or "linkedin" in type_raw:
        data["batch_flow"] = "linkedin"
        data["batch_type"] = "linkedin"
        data["requirement_type"] = "linkedin_pipeline"
        data["pipeline_target"] = "linkedin_pipeline"
        data["pipeline_page"] = "linkedin-pipeline"
    else:
        batch_raw = _clean(
            data.get("batch_flow") or data.get("batch_type")
            or data.get("requirement_type") or data.get("training_status")
        ).lower()
        pipeline_raw = " ".join(
            _clean(data.get(field)).lower()
            for field in ("pipeline_target", "pipeline_page")
            if _clean(data.get(field))
        )
        has_training_dates = any(
            _has_confirmed_requirement_value(data.get(field))
            for field in ("training_dates", "preferred_dates", "timeline_start", "timeline_end")
        )
        has_commercials = any(
            _has_confirmed_requirement_value(data.get(field))
            for field in (
                "budget", "budget_total", "budget_per_day", "client_budget_per_day",
                "budget_min", "budget_max", "budget_range", "commercial", "commercials",
            )
        )
        # An explicit flow is supplied by either the client email classifier or
        # the manual batch-flow selector. Preserve it over stale routing fields
        # and incidental words such as "proposed ToC" in a confirmed request.
        if "linkedin" in batch_raw:
            batch_flow = "linkedin"
        elif "proposal" in batch_raw:
            batch_flow = "proposal"
        elif "confirmed" in batch_raw:
            batch_flow = "confirmed"
        elif _has_explicit_proposal_intent(data):
            batch_flow = "proposal"
        elif "shortlist1" in pipeline_raw:
            batch_flow = "confirmed"
        elif "shortlist" in pipeline_raw:
            batch_flow = "proposal"
        else:
            batch_flow = "proposal" if not has_training_dates and not has_commercials else "confirmed"
        data["batch_flow"] = batch_flow
        data["batch_type"] = batch_flow
        data["requirement_type"] = "proposal_batch" if batch_flow == "proposal" else "confirmed_batch"
        data["pipeline_target"] = "shortlist" if batch_flow == "proposal" else "shortlist1"
        data["pipeline_page"] = "shortlist" if batch_flow == "proposal" else "shortlist1"
    data.setdefault("status", "active")
    data.setdefault("priority", "medium")
    data.setdefault("customer_id", data.get("client_email") or "manual")
    data.setdefault("metadata", {})

    if not data.get("training_dates") and (data["timeline_start"] or data["timeline_end"]):
        data["training_dates"] = " to ".join(part for part in [data["timeline_start"], data["timeline_end"]] if part)
    for field in ("duration_days", "duration_hours", "budget"):
        if data.get(field) not in (None, ""):
            data[field] = _safe_float(data.get(field), 0.0)
    from shared.requirement_duration import training_duration
    data.update(training_duration(data))
    return data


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
        "client_slots_email_id",
        "client_slot_error",
        "client_handoff_error_detail",
        "client_handoff_retry_after",
        "client_handoff_input_version",
        "client_handoff_package_id",
        "slot_status",
        "slot_reply_text",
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


async def _build_shortlist_for_requirement(
    db: AsyncIOMotorDatabase,
    requirement: Dict[str, Any],
) -> Dict[str, Any]:
    req_id = requirement.get("requirement_id")
    if not req_id:
        raise HTTPException(400, "Requirement id missing")
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Trainer matching service authentication is not configured")
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{settings.TRAINER_MATCHING_SERVICE_URL.rstrip('/')}/api/v1/trainers/shortlist/{req_id}/refresh",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json=jsonable_encoder(requirement),
            )
            response.raise_for_status()
            result = response.json()
    except httpx.HTTPStatusError as exc:
        detail = "Trainer matching service rejected the requirement"
        try:
            detail = str(exc.response.json().get("detail") or detail)
        except Exception:
            pass
        raise HTTPException(exc.response.status_code, detail) from exc
    except httpx.HTTPError as exc:
        logger.exception("Trainer matching service request failed")
        raise HTTPException(502, "Trainer matching service is unavailable") from exc

    now = datetime.utcnow()
    await db["requirements"].update_one(
        {"requirement_id": req_id},
        {"$set": {
            "total_matched": int(result.get("total_matched") or 0),
            "top_count": int(result.get("top_trainers") or 0),
            "top_n": int(result.get("top_trainers") or 0),
            "updated_at": now,
        }},
    )
    return result.get("shortlist") or {
        "requirement_id": req_id,
        "top_trainers": result.get("top_trainers_list") or [],
        "total_matched": int(result.get("total_matched") or 0),
        "total_trainers_scanned": int(result.get("total_trainers_scanned") or 0),
        "total_available": int(result.get("total_available") or 0),
        "pipeline_summary": result.get("pipeline_summary") or {},
    }


@router.get("")
async def list_requirements(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    customer_id: Optional[str] = None,
    company_id: Optional[str] = None,
    status: Optional[str] = None,
    pipeline: Optional[str] = None,
    batch_type: Optional[str] = None,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    query: dict = {}
    if customer_id:
        query["customer_id"] = customer_id
    if company_id:
        query["company_id"] = company_id
    if status:
        query["status"] = status
    pipeline_filter = _clean(pipeline or batch_type).lower()
    if pipeline_filter in {"proposal", "shortlist", "confirmed", "shortlist1"}:
        flow = "proposal" if pipeline_filter in {"proposal", "shortlist"} else "confirmed"
        target = "shortlist" if flow == "proposal" else "shortlist1"
        missing = {"$in": [None, ""]}
        query["$or"] = [
            {"batch_flow": {"$regex": flow, "$options": "i"}},
            {"batch_flow": missing, "batch_type": {"$regex": flow, "$options": "i"}},
            {"batch_flow": missing, "batch_type": missing, "requirement_type": {"$regex": flow, "$options": "i"}},
            {
                "batch_flow": missing,
                "batch_type": missing,
                "requirement_type": missing,
                "$or": [{"pipeline_page": target}, {"pipeline_target": target}],
            },
        ]
        if flow == "proposal":
            text_fields = (
                "client_requirement_text", "client_request", "original_body", "subject",
                "metadata.original_body", "metadata.original_subject",
            )
            query["$or"].append({
                "$and": [
                    {"$or": [
                        {field: {"$regex": signal, "$options": "i"}}
                        for field in text_fields
                        for signal in (
                            "proposal", "trainer options", "suitable trainer", "share profiles",
                            "trainer profiles?", "quotation", "quote",
                        )
                    ]},
                    {"$nor": [
                        {field: {"$regex": signal, "$options": "i"}}
                        for field in text_fields
                        for signal in (
                            "confirmed training", "training confirmed", "program confirmation",
                            "purchase order", "po no", "po number",
                        )
                    ]},
                ]
            })
    total = await db.requirements.count_documents(query)
    skip = (page - 1) * page_size
    cursor = db.requirements.find(query).skip(skip).limit(page_size).sort("created_at", -1)
    items = [_public_doc(d) async for d in cursor]
    pages = max(1, (total + page_size - 1) // page_size)
    return {
        "items": items,
        "requirements": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": pages,
    }


@router.post("", status_code=201)
async def create_requirement(
    payload: Dict[str, Any],
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    now = datetime.utcnow()
    doc = _normalise_requirement_payload(payload)
    req_id = doc.get("requirement_id") or f"REQ-{uuid.uuid4().hex[:8].upper()}"
    doc.update({"requirement_id": req_id, "created_at": now, "updated_at": now})
    await db.requirements.insert_one(doc)
    shortlist = await _build_shortlist_for_requirement(db, doc)
    top_trainers = shortlist.get("top_trainers", [])
    return {
        "requirement_id": req_id,
        "client_email": doc.get("client_email", ""),
        "total_trainers_scanned": shortlist.get("total_trainers_scanned", 0),
        "total_available": shortlist.get("total_available", 0),
        "total_matched": shortlist.get("total_matched", 0),
        "top_trainers": len(top_trainers),
        "emails_sent": 0,
        "emails_failed": 0,
        "top_trainers_list": top_trainers,
        "category_filter_applied": shortlist.get("category_filter_applied", False),
        "no_category_match": shortlist.get("no_category_match", False),
        "category_match_count": shortlist.get("category_match_count", 0),
        "pipeline_summary": shortlist.get("pipeline_summary", {}),
        "requirement": _public_doc(await db.requirements.find_one({"requirement_id": req_id})),
    }


@router.get("/generation-mode")
async def get_generation_mode(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Return the one global content-generation switch for all pipelines."""
    setting = await db["automation_settings"].find_one({"key": "generation_mode"}, {"_id": 0}) or {}
    return {"generation_mode": _clean(setting.get("value")).lower() or "template"}


@router.get("/internal/generation-mode")
async def internal_get_generation_mode(
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    setting = await db["automation_settings"].find_one({"key": "generation_mode"}, {"_id": 0}) or {}
    mode = _clean(setting.get("value")).lower()
    return {"generation_mode": mode if mode in {"ai", "template"} else "template"}


@router.put("/generation-mode")
async def set_generation_mode(payload: Dict[str, Any], db: AsyncIOMotorDatabase = Depends(get_db)):
    """Set AI/template generation globally; workflow rules remain deterministic."""
    mode = _clean(payload.get("generation_mode")).lower()
    if mode not in {"ai", "template"}:
        raise HTTPException(422, "generation_mode must be 'ai' or 'template'")
    now = datetime.utcnow()
    await db["automation_settings"].update_one(
        {"key": "generation_mode"},
        {"$set": {"value": mode, "updated_at": now}, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )
    return {"generation_mode": mode}


@router.get("/analysis/commercial")
async def list_commercial_analyses(
    limit: int = Query(50, ge=1, le=100),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Commercial comparison for requirements managed by the administrator."""
    items = []
    cursor = db.requirements.find({}).sort("updated_at", -1).limit(limit)
    async for doc in cursor:
        items.append(await _requirement_analysis(db, doc))
    return {"items": items, "total": len(items)}


@router.post("/{req_id}/refresh-shortlist")
async def refresh_shortlist(
    req_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Re-rank this requirement after trainer records are added or updated."""
    requirement = await db.requirements.find_one(_requirement_query(req_id), {"_id": 0})
    if not requirement:
        raise HTTPException(404, "Requirement not found")
    shortlist = await _build_shortlist_for_requirement(db, requirement)
    return {
        "requirement_id": requirement.get("requirement_id") or req_id,
        "total_trainers_scanned": shortlist.get("total_trainers_scanned", 0),
        "total_available": shortlist.get("total_available", 0),
        "total_matched": shortlist.get("total_matched", 0),
        "top_trainers": shortlist.get("top_trainers", []),
        "pipeline_summary": shortlist.get("pipeline_summary", {}),
    }


@router.post("/{req_id}/trainers/{trainer_id}/approve-profile")
async def approve_shortlisted_trainer_profile(
    req_id: str,
    trainer_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Approve an extracted profile before any trainer outreach can begin."""
    requirement = await db.requirements.find_one(_requirement_query(req_id), {"_id": 0, "requirement_id": 1})
    if not requirement:
        raise HTTPException(404, "Requirement not found")
    await approve_trainer_profile(trainer_id)
    shortlist = await _build_shortlist_for_requirement(db, requirement)
    return {
        "success": True,
        "requirement_id": requirement.get("requirement_id") or req_id,
        "top_trainers": shortlist.get("top_trainers", []),
    }


@router.get("/{req_id}")
async def get_requirement(
    req_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    doc = await db.requirements.find_one(_requirement_query(req_id))
    if not doc:
        raise HTTPException(404, "Requirement not found")
    return _public_doc(doc)


async def _requirement_analysis(db: AsyncIOMotorDatabase, requirement: Dict[str, Any]) -> Dict[str, Any]:
    req_id = requirement.get("requirement_id")
    shortlist = await get_shortlist(req_id)
    trainers = list(shortlist.get("top_trainers") or [])[:4]
    target_margin = _safe_float(requirement.get("minimum_margin_percent") or requirement.get("target_margin_percent"), 20.0)
    required_fields = {
        "training_requirement": requirement.get("technology_needed") or requirement.get("domain") or requirement.get("title"),
        "dates": requirement.get("training_dates") or requirement.get("timeline_start") or requirement.get("timeline_end"),
        "timing": requirement.get("timing"),
        "duration": _duration_days(requirement),
        "participants": requirement.get("participant_count") or requirement.get("participants"),
        "location": requirement.get("preferred_location") or requirement.get("location"),
        "mode": requirement.get("mode") or requirement.get("delivery_mode"),
        "client_budget": _client_budget(requirement),
    }
    missing = [label for label, value in required_fields.items() if value in (None, "", 0, 0.0)]
    confirmed = not missing or _clean(requirement.get("status")).lower() in {"confirmed", "active", "training_confirmed"}

    qtr_trainers: List[Dict[str, Any]] = []
    best_summary: Dict[str, Any] = {}
    for index, trainer in enumerate(trainers, start=1):
        options = _commercial_options_for_trainer(requirement, trainer)
        recommended = _recommend_option(options, target_margin)
        qtr = {
            "qtr": f"Qtr{index}",
            "trainer_id": trainer.get("trainer_id"),
            "trainer_name": trainer.get("name") or trainer.get("trainer_name") or "Trainer",
            "title": trainer.get("title") or trainer.get("role_designation") or "",
            "email": trainer.get("email") or trainer.get("trainer_email") or "",
            "phone": trainer.get("phone") or trainer.get("mobile") or trainer.get("contact_number") or "",
            "linkedin": trainer.get("linkedin") or trainer.get("linkedin_url") or "",
            "teams": trainer.get("teams") or trainer.get("teams_email") or "",
            "profile_description": trainer.get("profile_description") or trainer.get("description") or trainer.get("summary") or "",
            "resume_summary": trainer.get("resume_summary") or trainer.get("summary") or "",
            "resume_excerpt": _clean(trainer.get("resume") or trainer.get("combined_text"))[:2500],
            "skills": _as_list(trainer.get("skills") or trainer.get("technologies") or trainer.get("specialisation_tags")),
            "certifications": _as_list(trainer.get("certifications")),
            "past_clients": _as_list(trainer.get("past_clients")),
            "training_count": trainer.get("training_count") or "",
            "status": trainer.get("status") or trainer.get("pipeline_status") or "",
            "match_quality": trainer.get("match_quality") or "",
            "score_breakdown": trainer.get("score_breakdown") or {},
            "skill_match": trainer.get("match_score") or trainer.get("_match_score") or 0,
            "experience_years": trainer.get("experience_years") or 0,
            "availability": "Available" if trainer.get("pipeline_status") not in {"declined", "rejected"} else "Unavailable",
            "location": trainer.get("location") or "",
            "mode": requirement.get("mode") or requirement.get("delivery_mode") or "",
            "trainer_day_rate": _trainer_day_rate(trainer, requirement),
            "commercial_options": options,
            "recommended_option": recommended,
        }
        qtr_trainers.append(qtr)
        if recommended and (
            not best_summary
            or recommended.get("clahan_gross_profit", 0) > best_summary.get("recommended_option", {}).get("clahan_gross_profit", 0)
        ):
            best_summary = qtr

    selected = best_summary.get("recommended_option", {})
    if not trainers:
        explanation = "No shortlisted trainer is on this requirement yet, so a commercial recommendation is not available."
    elif not confirmed:
        explanation = "Requirement is pending confirmation. Complete the missing fields before commercial selection."
    else:
        explanation = "Complete the missing commercial inputs before selecting a trainer rate."
    if selected:
        trainer_name = best_summary.get("trainer_name", "the recommended trainer")
        explanation = (
            f"This is a {_duration_days(requirement):g}-day "
            f"{required_fields.get('mode') or 'training'} requirement. "
            f"{trainer_name} is the strongest commercial recommendation, and "
            f"{selected.get('model')} gives an expected Clahan profit of "
            f"INR {selected.get('clahan_gross_profit', 0):,.0f} at "
            f"{selected.get('profit_margin_percent', 0):.1f}% margin while staying within the client budget. "
            f"{selected.get('why_selected', '')}"
        )
    elif qtr_trainers and any(option.get("missing_trainer_commercial") for trainer in qtr_trainers for option in trainer.get("commercial_options", [])):
        explanation = (
            "Trainer commercial is missing for the shortlisted trainers, so PER_DAY, LUMPSUM, and PER_BATCH cannot be "
            "trusted yet. Confirm trainer day-wise or total commercial first; otherwise the margin will look like 100% "
            "because trainer cost is zero."
        )

    return {
        "requirement": _public_doc(requirement),
        "requirement_confirmed": confirmed,
        "missing_fields": missing,
        "matching_trainers": len(trainers),
        "qtr_trainers": qtr_trainers,
        "recommended_trainer": best_summary,
        "recommended_commercial": selected,
        "negotiation_required": bool(selected.get("negotiation_required")),
        "negotiation": {
            "required": bool(selected.get("negotiation_required")),
            "current_client_budget": _client_budget(requirement),
            "trainer_expected_rate": best_summary.get("trainer_day_rate", 0),
            "expected_margin_percent": selected.get("profit_margin_percent", 0),
            "minimum_margin_percent": target_margin,
            "negotiation_gap_percent": round(max(0.0, target_margin - selected.get("profit_margin_percent", 0)), 2) if selected else 0,
        },
        "explanation": explanation,
    }


@router.get("/{req_id}/commercial-analysis")
async def get_commercial_analysis(
    req_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    doc = await db.requirements.find_one(_requirement_query(req_id))
    if not doc:
        raise HTTPException(404, "Requirement not found")
    return await _requirement_analysis(db, doc)


@router.patch("/{req_id}")
async def update_requirement(
    req_id: str,
    payload: Dict[str, Any],
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    current = await db.requirements.find_one(_requirement_query(req_id))
    if not current:
        raise HTTPException(404, "Requirement not found")
    data = {k: v for k, v in payload.items() if v is not None}
    if not data:
        raise HTTPException(400, "No fields to update")
    # Content-generation preference only: commercial calculations and all
    # pipeline transitions stay deterministic system rules.
    if "generation_mode" in data:
        generation_mode = _clean(data["generation_mode"]).lower()
        if generation_mode not in {"ai", "template"}:
            raise HTTPException(422, "generation_mode must be 'ai' or 'template'")
        data["generation_mode"] = generation_mode
    if "top_n" in data:
        data["top_n"] = 5
    if any(key in data for key in ("technology_needed", "domain", "title", "job_title")):
        data = _normalise_requirement_payload(data, current)
    elif any(key in data for key in ("client_company", "client_email", "company_id", "client_name")):
        data = _normalise_requirement_payload(data, current)
    data.pop("_id", None)
    data["updated_at"] = datetime.utcnow()
    requirement_id = current.get("requirement_id") or req_id
    selection_changed = "selected_trainer_id" in data
    selected_trainer_id = str(data.get("selected_trainer_id") or "") if selection_changed else str(current.get("selected_trainer_id") or "")
    schedule_changed = any(key in data for key in ("timeline_start", "timeline_end", "training_dates", "preferred_dates", "dates"))
    terminal_status = _clean(data.get("status")).lower() in {"cancelled", "canceled", "closed", "stopped", "role_filled", "filled"}
    if terminal_status:
        acquired, reservation_status, reserved_dates = await sync_trainer_availability(
            requirement_id, "", {**current, **data, "requirement_id": requirement_id},
        )
        if not acquired:
            raise HTTPException(409, reservation_status)
        data["availability_reservation_status"] = reservation_status
        data["availability_reserved_dates"] = reserved_dates
    elif selection_changed or (schedule_changed and selected_trainer_id):
        schedule_requirement = {**current, **data, "requirement_id": requirement_id}
        acquired, reservation_status, reserved_dates = await sync_trainer_availability(
            requirement_id, selected_trainer_id, schedule_requirement,
        )
        if not acquired:
            raise HTTPException(409, reservation_status)
        data["availability_reservation_status"] = reservation_status
        data["availability_reserved_dates"] = reserved_dates
    result = await db.requirements.update_one(_requirement_query(req_id), {"$set": data})
    if result.matched_count == 0:
        raise HTTPException(404, "Requirement not found")
    selected_trainer_changed = bool(
        data.get("selected_trainer_id")
        and str(data.get("selected_trainer_id")) != str(current.get("selected_trainer_id") or "")
    )
    if data.get("selected_trainer_id"):
        selected_id = str(data["selected_trainer_id"])
        selected_name = data.get("selected_trainer_name") or ""
        selection = await select_shortlist_trainer(
            current.get("requirement_id") or req_id, selected_id, selected_name,
        )
        selected_trainer = selection.get("trainer") or {}
        if selected_trainer_changed:
            trainer = selected_trainer
            trainer_name = _clean(data.get("selected_trainer_name") or trainer.get("name") or trainer.get("trainer_name"))
            trainer_phone = _clean(
                trainer.get("whatsapp") or trainer.get("whatsapp_number") or trainer.get("phone")
                or trainer.get("mobile") or trainer.get("contact_number")
            )
            client_phone = _clean(current.get("client_whatsapp") or current.get("client_phone"))
            group_payload = {
                "requirement_id": current.get("requirement_id") or req_id,
                "trainer_id": selected_id,
                "trainer_name": trainer_name or "Trainer",
                "trainer_phone": trainer_phone,
                "client_name": _clean(current.get("client_name") or current.get("client_company")) or "Client",
                "client_phone": client_phone,
                "whatsapp_group_status": "pending",
            }
            settings = get_settings()
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    response = await client.post(
                        f"{settings.NOTIFICATION_SERVICE_URL.rstrip('/')}/api/v1/internal/notifications/whatsapp/groups/trainer-selection",
                        json=group_payload,
                        headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                    )
                if response.status_code >= 400:
                    raise RuntimeError(f"Notification service returned {response.status_code}")
                group_result = response.json()
                group_status = group_result.get("status") or "awaiting_invite_webhook"
                await db.requirements.update_one(
                    _requirement_query(req_id),
                    {"$set": {"whatsapp_training_group.status": group_status, "whatsapp_training_group.trainer_id": selected_id, "updated_at": datetime.utcnow()}},
                )
            except Exception as exc:
                logger.warning("Trainer-selection WhatsApp group request failed for %s: %s", req_id, exc)
                await db.requirements.update_one(
                    _requirement_query(req_id),
                    {"$set": {"whatsapp_training_group.status": "staff_action_required", "whatsapp_training_group.trainer_id": selected_id, "updated_at": datetime.utcnow()}},
                )
    # A handoff paused for confirmed lab-cost inputs must resume after an
    # operator supplies one.  Mark only the linked paused trainer replies for
    # reprocessing; completed handoffs and unrelated inbox messages remain
    # untouched.  The scheduler then performs the normal idempotent delivery.
    handoff_input_fields = {
        "fx_rate", "participant_count", "participants", "lab_hours_per_day",
        "cloud_provider", "cloud_region", "cloud_regions",
    }
    if handoff_input_fields.intersection(data):
        await retry_client_handoff_emails(current.get("requirement_id") or req_id)
    updated = await db.requirements.find_one(_requirement_query(req_id))
    return _public_doc(updated)


@router.delete("/{req_id}", status_code=204)
async def delete_requirement(
    req_id: str,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    doc = await db.requirements.find_one(_requirement_query(req_id), {"_id": 0})
    requirement_id = (doc or {}).get("requirement_id") or req_id
    await delete_requirement_trainer_state(requirement_id)
    result = await db.requirements.delete_one(_requirement_query(req_id))
    now = datetime.utcnow()
    await db["deleted_requirements"].update_one(
        {"requirement_id": requirement_id},
        {
            "$set": {
                "requirement_id": requirement_id,
                "deleted_at": now,
                "source_email_id": (doc or {}).get("metadata", {}).get("source_email_id", ""),
                "gmail_message_id": (doc or {}).get("metadata", {}).get("gmail_message_id", ""),
                "latest_gmail_message_id": (doc or {}).get("metadata", {}).get("latest_gmail_message_id", ""),
                "gmail_thread_id": (doc or {}).get("metadata", {}).get("gmail_thread_id", ""),
                "client_email": (doc or {}).get("client_email", ""),
                "client_name": (doc or {}).get("client_name", ""),
                "client_company": (doc or {}).get("client_company", ""),
                "technology_needed": (doc or {}).get("technology_needed", ""),
                "domain": (doc or {}).get("domain", ""),
            },
            "$setOnInsert": {"created_at": now},
        },
        upsert=True,
    )
    source_email_id = (doc or {}).get("metadata", {}).get("source_email_id") or ""
    gmail_message_id = (doc or {}).get("metadata", {}).get("gmail_message_id") or ""
    await mark_requirement_source_deleted(
        requirement_id,
        source_email_id=source_email_id,
        gmail_message_id=gmail_message_id,
    )



# ─── Client PO + budget routes ────────────────────────────────────────────────

from pydantic import BaseModel as _BaseModel
import httpx as _httpx


class ClientPORequest(_BaseModel):
    client_email: str = ""
    client_name: str = ""
    trainer_id: str = ""
    trainer_name: str = ""
    subject: str = ""
    body: str = ""
    notes: str = ""
    training_dates: str = ""


class BudgetIncreaseRequest(_BaseModel):
    current_budget: float = 0.0
    requested_budget: float = 0.0
    reason: str = ""
    client_email: str = ""


class InvoiceFromPORequest(_BaseModel):
    invoice_number: str = ""
    trainer_id: str = ""
    client_email: str = ""
    client_name: str = ""
    client_po_number: str = ""
    client_po_date: str = ""
    client_billing_address: str = ""
    client_gstin: str = ""
    client_pan: str = ""
    training_dates: str = ""
    duration_days: float = 0
    mode: str = ""
    day_rate: float = 0.0
    total_amount: float = 0.0
    gst_rate: float = 18.0
    payment_terms: str = ""
    client_po_notes: str = ""
    technology: str = ""
    course_name: str = ""
    items: List[Dict[str, Any]] = []
    gst_number: str = ""
    invoice_date: str = ""
    due_date: str = ""
    invoice_type: str = ""
    tax_type: str = ""
    hsn_sac: str = ""
    quantity: float = 0.0
    additional_notes: str = ""
    company_name: str = ""
    company_address: str = ""
    company_email: str = ""
    company_contact: str = ""
    company_pan: str = ""
    company_gst: str = ""
    bank_account_no: str = ""
    bank_ifsc: str = ""
    place_of_supply: str = ""
    signatory_name: str = ""


@router.post("/{req_id}/request-client-po")
async def request_client_po(
    req_id: str,
    payload: ClientPORequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Send a Purchase Order request email to the client for a requirement."""
    doc = await db.requirements.find_one({"requirement_id": req_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Requirement not found")

    client_email = payload.client_email or doc.get("client_email", "")
    if not client_email:
        raise HTTPException(400, "client_email is required")

    subject = payload.subject or f"Request for Purchase Order"
    training_dates = payload.training_dates or doc.get('training_dates') or doc.get('timeline_start') or ''
    tech = doc.get('technology_needed') or doc.get('technology') or 'DevOps'
    day_rate = 'To be confirmed'
    lab_line = ''
    commercial_lines = ''

    if payload.body:
        body = payload.body
    else:
        from shared.commercial_policy import commercial_breakdown
        commercials = commercial_breakdown(doc)
        if commercials["needs_lab_price"]:
            raise HTTPException(
                400,
                "The client budget covers training and lab work. Send or approve the lab workbook before requesting the client PO.",
            )
        if commercials["invalid"]:
            raise HTTPException(400, "The client combined budget is lower than the lab commercial amount.")
        duration = str(
            doc.get('duration_text')
            or doc.get('training_duration')
            or doc.get('duration')
            or (f"{doc.get('duration_hours')} hours" if doc.get('duration_hours') else "")
            or (f"{doc.get('duration_days')} days" if doc.get('duration_days') else "")
            or 'To be confirmed'
        )
        duration_line = f"- **Duration:** {duration}\n" if duration else ''
        dates_line = f"- **Training Dates:** {training_dates}\n" if training_dates else ''
        mode_text = " / ".join(str(v) for v in [doc.get('mode') or doc.get('delivery_mode'), doc.get('location')] if v)
        mode_line = f"- **Mode/Location:** {mode_text}\n" if mode_text else ''
        participant_count = doc.get('participant_count') or doc.get('participants')
        participant_line = f"- **Participants:** {participant_count}\n" if participant_count else ''
        latest_commercial_value = await _latest_client_commercial(db, req_id, payload.trainer_id)
        commercial_value = commercials["training_client_amount"] or latest_commercial_value
        if commercial_value:
            try:
                amount = float(commercial_value)
                day_rate = f"INR {amount:,.0f}" + (" total" if commercials["training_client_amount"] else " per day/session")
            except (TypeError, ValueError):
                day_rate = f"{commercial_value} per day/session"
        else:
            raise HTTPException(
                400,
                "Client commercial amount is required before the PO request can be sent.",
            )
        lab_line = ""
        po_instruction = "Kindly share the Purchase Order (PO) at your earliest convenience so that we can proceed with trainer confirmation and the remaining training arrangements."
        if commercials["lab_client_amount"]:
            lab_line = (
                f"- **Training services:** INR {commercials['training_client_amount']:,.0f}\n"
                f"- **Lab services:** INR {commercials['lab_client_amount']:,.0f}\n"
                f"- **Total client commercial:** INR {commercials['total_client_amount']:,.0f}\n"
            )
            po_instruction = (
                "Kindly issue one PO with separate Training Services and Lab Services line items using the above amounts. "
                "Clahan will issue the training and lab invoices separately."
            )
        commercial_lines = lab_line or f"- **Training Commercials:** {day_rate}\n"
        body = (
            f"Dear {payload.client_name or doc.get('client_name') or doc.get('client_company') or 'Client'},\n\n"
            f"Thank you for confirming the **{tech}** training requirement.\n\n"
            f"We have identified a suitable trainer for this engagement.\n\n"
            f"**Training Details:**\n\n"
            f"- **Domain:** {tech}\n"
            f"{duration_line}"
            f"{dates_line}"
            f"{mode_line}"
            f"{participant_line}"
            f"{commercial_lines}\n"
            f"{po_instruction}\n\n"
            f"Please let us know if you require any additional information.\n\n"
            f"Regards,\nRecruitment Team\nClahan Technologies"
        )

    try:
        async with _httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                "http://email-service:8002/api/v1/email/send",
                json={
                    "to": client_email,
                    "subject": subject,
                    "body": body,
                    "requirement_id": req_id,
                    "mail_type": "client_po_request",
                    "trainer_id": payload.trainer_id,
                    "trainer_name": payload.trainer_name,
                    # A network retry after the mail service accepted the
                    # request must not send a second PO request to the client.
                    "idempotency_key": f"client-po-request:{req_id}",
                    # The verified body stays in the request. When Dashboard AI
                    # is on, email-service rewrites the wording and keeps the facts.
                    "ai_generate": await application_ai_enabled(db),
                    "ai_context": {
                        "workflow": "client_po_request",
                        "batch_type": "proposal" if "proposal" in str(doc.get("batch_flow") or doc.get("batch_type") or doc.get("requirement_type") or "").lower() else "confirmed",
                        "requirement_id": req_id,
                        "client_name": payload.client_name or doc.get("client_name") or doc.get("client_company") or "",
                        "trainer_name": payload.trainer_name or "",
                        "technology": doc.get("technology_needed") or doc.get("technology") or "",
                        "training_dates": training_dates,
                        "commercial": commercial_lines.strip() or day_rate,
                        "requested_action": "share the purchase order",
                    },
                },
            )
            response.raise_for_status()
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc

    now = datetime.utcnow()
    await db.requirements.update_one(
        {"requirement_id": req_id},
        {"$set": {
            "client_po_requested": True,
            "client_po_requested_at": now,
            "po_request_status": "requested",
            "po_requested_at": now,
            "updated_at": now,
        }},
    )
    return {"success": True, "requirement_id": req_id, "sent_to": client_email}


@router.post("/{req_id}/request-client-budget-increase")
async def request_client_budget_increase(
    req_id: str,
    payload: BudgetIncreaseRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Email the client requesting a budget increase for a requirement."""
    doc = await db.requirements.find_one({"requirement_id": req_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Requirement not found")

    client_email = payload.client_email or doc.get("client_email", "")
    if not client_email:
        raise HTTPException(400, "client_email is required")

    subject = f"Budget Increase Request — {req_id}"
    body = (
        f"Dear {doc.get('client_name') or doc.get('client_company') or 'Client'},\n\n"
        f"We are writing regarding training requirement {req_id}.\n\n"
        f"The current approved budget is ₹{payload.current_budget:,.0f}. "
        f"Based on trainer profiles and market rates, we would like to request an "
        f"increase to ₹{payload.requested_budget:,.0f}.\n\n"
        f"Reason: {payload.reason or 'Market rate adjustment required.'}\n\n"
        "Please confirm your approval at your earliest convenience.\n\n"
        "Regards,\nTrainerSync Team"
    )

    try:
        async with _httpx.AsyncClient(timeout=30) as client:
            await client.post(
                "http://email-service:8002/api/v1/email/send",
                json={
                    "to": client_email,
                    "subject": subject,
                    "body": body,
                    "requirement_id": req_id,
                    "mail_type": "budget_increase_request",
                    "ai_generate": await application_ai_enabled(db),
                    "ai_context": {
                        "workflow": "budget_increase_request",
                        "requirement_id": req_id,
                        "current_budget": payload.current_budget,
                        "requested_budget": payload.requested_budget,
                        "reason": payload.reason,
                    },
                },
            )
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc

    now = datetime.utcnow()
    await db.requirements.update_one(
        {"requirement_id": req_id},
        {"$set": {
            "budget_increase_requested": True,
            "budget_increase_amount": payload.requested_budget,
            "budget_increase_requested_at": now,
            "updated_at": now,
        }},
    )
    return {"success": True, "requirement_id": req_id, "sent_to": client_email,
            "requested_budget": payload.requested_budget}


@router.post("/{req_id}/client-po/generate-invoice")
async def generate_invoice_from_requirement_po(
    req_id: str,
    payload: InvoiceFromPORequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Generate an invoice from the PO linked to a requirement via trainer-service."""
    doc = await db.requirements.find_one({"requirement_id": req_id}, {"_id": 0})
    if not doc:
        raise HTTPException(404, "Requirement not found")
    settings = get_settings()

    # Find linked PO
    po = await purchase_order_for_requirement(req_id)
    if not po:
        trainer_id = payload.trainer_id or doc.get("selected_trainer_id") or f"MANUAL-{req_id}"

        items = payload.items or []
        if not items:
            amount = float(payload.total_amount or 0.0)
            try:
                duration = float(payload.duration_days or doc.get("duration_days") or 1)
            except (TypeError, ValueError):
                duration = 1
            if duration <= 0:
                duration = 1
            if amount <= 0:
                raise HTTPException(400, "Invoice items or total_amount are required when no linked purchase order exists")

            items = [{
                "description": f"{payload.course_name or payload.technology or doc.get('technology_needed') or 'Training'} Training",
                "hsn_sac": "999293",
                "quantity": 1,
                "rate": amount,
                "amount": amount,
            }]

        po_payload = {
            "requirement_id": req_id,
            "trainer_id": trainer_id,
            "vendor_name": doc.get("selected_trainer_name", "") or "Manual Invoice",
            "client_name": payload.client_name or doc.get("client_name") or doc.get("client_company", ""),
            "client_email": payload.client_email or doc.get("client_email", ""),
            "client_po_number": payload.client_po_number or doc.get("client_po_number", ""),
            "client_po_date": payload.client_po_date or doc.get("client_po_date", ""),
            "client_billing_address": payload.client_billing_address or doc.get("client_billing_address", ""),
            "client_gstin": payload.client_gstin or doc.get("client_gstin", ""),
            "client_pan": payload.client_pan or doc.get("client_pan", ""),
            "training_domain": payload.technology or payload.course_name or doc.get("technology_needed", ""),
            "training_dates": payload.training_dates or doc.get("training_dates", ""),
            "mode": payload.mode or doc.get("mode", ""),
            "duration": str(payload.duration_days or doc.get("duration_days", "")),
            "day_rate": payload.day_rate,
            "total_amount": payload.total_amount,
            "gst_rate": payload.gst_rate,
            "payment_terms": payload.payment_terms,
            "items": items,
            "notes": payload.client_po_notes or payload.additional_notes or "",
            "company_name": payload.company_name,
            "company_address": payload.company_address,
            "company_email": payload.company_email,
            "company_contact": payload.company_contact,
            "company_pan": payload.company_pan,
            "company_gst": payload.company_gst or payload.gst_number,
            "bank_account_no": payload.bank_account_no,
            "bank_ifsc": payload.bank_ifsc,
            "place_of_supply": payload.place_of_supply,
            "signatory_name": payload.signatory_name,
        }

        try:
            async with _httpx.AsyncClient(timeout=30) as client:
                po_resp = await client.post(
                    f"{settings.PURCHASE_ORDER_SERVICE_URL.rstrip('/')}/api/v1/purchase-orders/generate",
                    json=po_payload,
                )
            if po_resp.status_code >= 400:
                raise HTTPException(502, f"Purchase order service error: {po_resp.text[:200]}")
            po = po_resp.json().get("purchase_order") or {}
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(502, str(exc)) from exc

    po_id = po.get("po_id", "")
    if not po_id:
        raise HTTPException(502, "Unable to determine purchase order id")
    po_update = {
        "client_name": payload.client_name or po.get("client_name") or doc.get("client_name") or doc.get("client_company", ""),
        "client_email": payload.client_email or po.get("client_email") or doc.get("client_email", ""),
        "client_po_number": payload.client_po_number or po.get("client_po_number") or po.get("po_number", ""),
        "po_number": payload.client_po_number or po.get("po_number") or po_id,
        "client_po_date": payload.client_po_date or po.get("client_po_date", ""),
        "client_billing_address": payload.client_billing_address or po.get("client_billing_address", ""),
        "client_gstin": payload.client_gstin or po.get("client_gstin", ""),
        "client_pan": payload.client_pan or po.get("client_pan", ""),
        "training_domain": payload.technology or payload.course_name or po.get("training_domain") or doc.get("technology_needed", ""),
        "training_dates": payload.training_dates or po.get("training_dates", ""),
        "duration": str(payload.duration_days or po.get("duration") or doc.get("duration_days", "")),
        "mode": payload.mode or po.get("mode", ""),
        "day_rate": payload.day_rate or po.get("day_rate", 0.0),
        "total_amount": payload.total_amount or po.get("total_amount", 0.0),
        "gst_rate": payload.gst_rate,
        "payment_terms": payload.payment_terms or po.get("payment_terms", ""),
        "items": payload.items or po.get("items", []),
        "notes": payload.client_po_notes or payload.additional_notes or po.get("notes", ""),
        "company_name": payload.company_name or po.get("company_name", ""),
        "company_address": payload.company_address or po.get("company_address", ""),
        "company_email": payload.company_email or po.get("company_email", ""),
        "company_contact": payload.company_contact or po.get("company_contact", ""),
        "company_pan": payload.company_pan or po.get("company_pan", ""),
        "company_gst": payload.company_gst or payload.gst_number or po.get("company_gst", ""),
        "bank_account_no": payload.bank_account_no or po.get("bank_account_no", ""),
        "bank_ifsc": payload.bank_ifsc or po.get("bank_ifsc", ""),
        "place_of_supply": payload.place_of_supply or po.get("place_of_supply", ""),
        "signatory_name": payload.signatory_name or po.get("signatory_name", ""),
    }
    await update_purchase_order(po_id, po_update)
    try:
        async with _httpx.AsyncClient(timeout=30) as client:
            r = await client.post(
                f"{settings.INVOICE_SERVICE_URL.rstrip('/')}/api/v1/purchase-orders/{po_id}/generate-invoice",
                json={
                    "invoice_number": payload.invoice_number,
                    "gst_number": payload.gst_number,
                    "invoice_date": payload.invoice_date,
                    "due_date": payload.due_date,
                    "invoice_type": payload.invoice_type,
                    "tax_type": payload.tax_type,
                    "gst_rate": payload.gst_rate,
                    "additional_notes": payload.additional_notes,
                    "company_name": payload.company_name,
                    "company_address": payload.company_address,
                    "company_email": payload.company_email,
                    "company_contact": payload.company_contact,
                    "company_pan": payload.company_pan,
                    "company_gst": payload.company_gst or payload.gst_number,
                    "bank_account_no": payload.bank_account_no,
                    "bank_ifsc": payload.bank_ifsc,
                    "place_of_supply": payload.place_of_supply,
                    "signatory_name": payload.signatory_name,
                    "gst_number": payload.company_gst or payload.gst_number,
                },
            )
        if r.status_code < 400:
            return r.json()
        raise HTTPException(502, f"Trainer service error: {r.text[:200]}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc
