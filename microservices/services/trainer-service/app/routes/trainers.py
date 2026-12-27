"""CRUD endpoints for trainers."""
import io
import hmac
import math
import re
import uuid
import zipfile
from datetime import datetime
from typing import Any, Dict, List, Optional

from bson import ObjectId
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

from app.config import get_settings
from app.clients.resume_evidence import request_resume_evidence
from app.clients.workflow_context import get_curriculum_domain_terms
from shared.database.service import get_db
from shared.trainer_identity import count_unique_trainers, trainer_identity_key_expression

router = APIRouter()


@router.get("/internal/dashboard-summary")
async def internal_dashboard_summary(
    since: datetime,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    trainers = db["trainers"]
    return {
        "total": await count_unique_trainers(trainers),
        "confirmed": await count_unique_trainers(trainers, {"status": "confirmed"}),
        "confirmed_since": await count_unique_trainers(
            trainers, {"status": "confirmed", "created_at": {"$gte": since}},
        ),
        "shortlists_total": await db["shortlists"].count_documents({}),
    }


@router.get("/internal/dashboard-analytics")
async def internal_dashboard_analytics(
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    pipeline = [
        {"$unwind": "$top_trainers"},
        {"$group": {"_id": "$top_trainers.pipeline_status", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
    ]
    stages = {
        str(row["_id"]): int(row.get("count") or 0)
        async for row in db["shortlists"].aggregate(pipeline)
        if row.get("_id")
    }
    total_in_pipeline = await db["shortlists"].count_documents({
        "top_trainers.pipeline_status": {"$in": [
            "shortlisted", "mail1_sent", "waiting_reply1", "waiting_reply2", "interested",
            "selected", "toc_requested", "training_confirmed", "po_requested", "client_po_received",
            "invoice_generated", "invoice_sent",
        ]}
    })
    return {"stages": stages, "total_in_pipeline": total_in_pipeline}


@router.get("/internal/by-id/{trainer_id}")
async def internal_trainer_by_id(
    trainer_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    trainer = await db["trainers"].find_one({"trainer_id": trainer_id}, {"_id": 0})
    return {"trainer": trainer or {}}


@router.get("/internal/by-id/{trainer_id}/travel-profile")
async def internal_trainer_travel_profile(
    trainer_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return only traveler details needed for an approved booking workflow."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    trainer = await db["trainers"].find_one(
        {"trainer_id": trainer_id}, {"_id": 0, "name": 1, "email": 1, "phone": 1},
    )
    return {"trainer": trainer or {}}


@router.get("/internal/categorisation-candidates")
async def internal_trainer_categorisation_candidates(
    limit: int = Query(default=20, ge=1, le=100),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return bounded trainer-owned profiles needing AI categorisation."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    projection = {
        "_id": 0, "trainer_id": 1, "name": 1, "technologies": 1, "skills": 1,
        "certifications": 1, "experience_years": 1, "summary": 1, "past_clients": 1,
        "training_count": 1, "location": 1, "category": 1, "secondary_categories": 1,
        "specialty_tags": 1, "primary_category": 1,
    }
    query = {"$or": [
        {"primary_category": {"$exists": False}},
        {"primary_category": None},
        {"primary_category": ""},
    ]}
    trainers = await db["trainers"].find(query, projection).limit(limit).to_list(length=limit)
    return {"trainers": trainers}


@router.patch("/internal/by-id/{trainer_id}/categorisation")
async def internal_apply_trainer_categorisation(
    trainer_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Apply an allowlisted categorisation result to its trainer-owned profile."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    allowed = {
        "primary_category", "secondary_categories", "domain", "specialisation_tags",
        "industry_focus", "skill_level_map", "language_of_delivery", "confidence",
        "needs_review", "reasoning", "categorisation_model",
    }
    if not payload or set(payload) - allowed:
        raise HTTPException(422, "Categorisation result contains unsupported fields")
    updates = dict(payload)
    if "primary_category" in updates:
        updates["technology_category"] = updates["primary_category"]
    updates["updated_at"] = datetime.utcnow()
    result = await db["trainers"].update_one({"trainer_id": trainer_id}, {"$set": updates})
    if not result.matched_count:
        raise HTTPException(404, "Trainer not found")
    return {"updated": True, "trainer_id": trainer_id}


@router.patch("/internal/by-id/{trainer_id}/approve-profile")
async def internal_approve_trainer_profile(
    trainer_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    result = await db["trainers"].update_one(
        {"trainer_id": trainer_id},
        {"$set": {"needs_review": False, "profile_reviewed_at": datetime.utcnow(), "updated_at": datetime.utcnow()}},
    )
    if not result.matched_count:
        raise HTTPException(404, "Trainer not found")
    return {"success": True, "trainer_id": trainer_id}


@router.get("/internal/by-email")
async def internal_trainer_by_email(
    email: str = Query(..., min_length=3, max_length=320),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Resolve resume duplicate identity without exposing trainer storage."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    normalized_email = str(email or "").strip().lower()
    if not normalized_email or "@" not in normalized_email:
        raise HTTPException(422, "A valid email is required")
    trainer = await db["trainers"].find_one(
        {"email": {"$regex": "^" + re.escape(normalized_email) + "$", "$options": "i"}},
        {"_id": 0, "trainer_id": 1},
    )
    return {"trainer_id": str((trainer or {}).get("trainer_id") or "")}


@router.post("/internal/by-ids")
async def internal_trainers_by_ids(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    raw_ids = payload.get("trainer_ids")
    if not isinstance(raw_ids, list) or len(raw_ids) > 200:
        raise HTTPException(422, "trainer_ids must be a list of at most 200 IDs")
    trainer_ids = list(dict.fromkeys(
        str(value).strip() for value in raw_ids if value is not None and str(value).strip()
    ))
    if not trainer_ids:
        return {"trainers": {}}
    documents = await db["trainers"].find(
        {"trainer_id": {"$in": trainer_ids}}, {"_id": 0},
    ).limit(200).to_list(length=200)
    return {"trainers": {str(document.get("trainer_id")): document for document in documents}}


@router.post("/internal/profiles/by-owner-ids")
async def internal_profiles_by_owner_ids(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return the minimal trainer profile fields needed by the LMS team view."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    raw_ids = payload.get("owner_user_ids")
    if not isinstance(raw_ids, list) or len(raw_ids) > 500:
        raise HTTPException(422, "owner_user_ids must be a list of at most 500 IDs")
    owner_ids = list(dict.fromkeys(
        str(value).strip() for value in raw_ids if value is not None and str(value).strip()
    ))
    if not owner_ids:
        return {"profiles": {}}
    documents = await db["trainer_profiles"].find(
        {"owner_user_id": {"$in": owner_ids}},
        {"_id": 0, "owner_user_id": 1, "profile_name": 1, "email": 1},
    ).limit(500).to_list(length=500)
    return {"profiles": {str(document.get("owner_user_id")): document for document in documents}}


@router.get("/internal/matching-candidates")
async def internal_matching_candidates(
    limit: int = Query(default=5000, ge=1, le=10000),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Provide non-sensitive trainer evidence to the matching bounded context."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    projection = {"_id": 0, "resume": 0, "combined_text": 0}
    documents = await db["trainers"].find(
        {"status": {"$nin": ["rejected", "declined", "interested", "confirmed"]}}, projection
    ).limit(limit).to_list(length=limit)
    for document in documents:
        document["_id"] = str(document.get("_id", ""))
    return {"trainers": documents, "count": len(documents)}


@router.get("/internal/outreach-evidence")
async def internal_outreach_evidence(
    email: str = Query(default="", max_length=320),
    trainer_ids: List[str] = Query(default=[]),
    topics: List[str] = Query(default=[]),
    limit: int = Query(default=5, ge=1, le=10),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Give LinkedIn outreach a small, allowlisted trainer evidence view."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    normalized_ids = list(dict.fromkeys(value.strip() for value in trainer_ids if value.strip()))[:10]
    normalized_topics = list(dict.fromkeys(value.strip() for value in topics if value.strip()))[:8]
    normalized_email = email.strip().lower()
    if normalized_email:
        query: Dict[str, Any] = {
            "email": {"$regex": "^" + re.escape(normalized_email) + "$", "$options": "i"},
            "status": {"$nin": ["rejected", "declined"]},
        }
        projection = {"_id": 0, "trainer_id": 1}
        limit = 1
    elif normalized_ids:
        query = {
            "trainer_id": {"$in": normalized_ids},
            "status": {"$nin": ["rejected", "declined"]},
        }
        projection = {"_id": 0, "trainer_id": 1, "name": 1, "skills": 1,
                      "technologies": 1, "experience_years": 1, "certifications": 1}
    elif normalized_topics:
        pattern = "|".join(re.escape(value) for value in normalized_topics)
        query = {
            "$or": [
                {field: {"$regex": pattern, "$options": "i"}}
                for field in ("skills", "technologies")
            ],
            "status": {"$nin": ["rejected", "declined"]},
        }
        projection = {"_id": 0, "trainer_id": 1, "name": 1, "skills": 1,
                      "technologies": 1, "experience_years": 1, "certifications": 1}
    else:
        return {"trainers": []}
    rows = await db["trainers"].find(query, projection).limit(limit).to_list(length=limit)
    return {"trainers": [row for row in rows if row.get("trainer_id")]}


@router.get("/internal/export")
async def internal_export_trainers(
    limit: int = Query(default=500, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    category: str = Query(default="", max_length=120),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Provide bounded trainer records for document-service exports."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    query: Dict[str, Any] = {}
    if category.strip():
        query["technology_category"] = {"$regex": re.escape(category.strip()), "$options": "i"}
    documents = await db["trainers"].find(
        query, {"_id": 0, "resume": 0, "combined_text": 0},
    ).sort("_id", 1).skip(offset).limit(limit).to_list(length=limit)
    return {"items": documents, "next_offset": offset + len(documents) if len(documents) == limit else None}


@router.get("/internal/count")
async def internal_trainer_count(
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    return {"count": await db["trainers"].count_documents({})}


@router.post("/internal/resume-profile/confirm")
async def internal_confirm_resume_profile(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Apply reviewed resume evidence to trainer records owned by this service."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")

    trainer_id = str(payload.get("trainer_id") or "").strip()
    profile = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
    corrections = payload.get("corrections") if isinstance(payload.get("corrections"), dict) else {}
    profile = {**profile, **corrections}
    allowed = {
        "name", "email", "phone", "location", "linkedin", "role_designation",
        "experience_years", "experience_raw", "skills", "technologies",
        "technology_category", "primary_category", "secondary_categories", "category", "domain", "summary",
        "education", "domain_experience", "experience_by_domain", "certifications",
        "training_count", "past_clients", "day_rate", "hourly_rate", "profile_score",
        "resume_rank_score", "trainer_rating", "score_breakdown",
    }
    fields = {key: value for key, value in profile.items()
              if key in allowed and value not in (None, "", [])}
    if not fields.get("name") and not fields.get("email"):
        raise HTTPException(422, "Add a trainer name or email before confirming this resume")

    existing = await db["trainers"].find_one(
        {"trainer_id": trainer_id}, {"_id": 0, "trainer_id": 1, "created_at": 1, "status": 1}
    ) if trainer_id else None
    if not existing and fields.get("email"):
        existing = await db["trainers"].find_one(
            {"email": {"$regex": f"^{re.escape(str(fields['email']))}$", "$options": "i"}},
            {"_id": 0, "trainer_id": 1, "created_at": 1, "status": 1},
        )
    if str((existing or {}).get("status") or "").strip().lower() in {"rejected", "declined"}:
        return {"trainer_id": str(existing.get("trainer_id") or trainer_id), "action": "existing_exclusion_preserved"}
    if existing:
        trainer_id = str(existing.get("trainer_id") or trainer_id)

    now = datetime.utcnow()
    updates = {**fields, "needs_review": False, "updated_at": now}
    if payload.get("extracted_text"):
        updates["resume"] = str(payload["extracted_text"])[:50000]
    if not existing:
        updates.update({"trainer_id": trainer_id, "source": "resume_upload", "status": "new", "created_at": now})
    await db["trainers"].update_one(
        {"trainer_id": trainer_id}, {"$set": updates}, upsert=not bool(existing)
    )
    return {"trainer_id": trainer_id, "action": "updated" if existing else "inserted"}


@router.get("/internal/agent-candidates")
async def internal_agent_application_candidates(
    limit: int = Query(default=25, ge=1, le=100),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    rows = await db["trainer_profiles"].find(
        {"status": "pending_review", "source_category": "trainer_registration"},
        {"_id": 0, "owner_user_id": 1, "profile_name": 1, "email": 1,
         "experience_years": 1, "linkedin_url": 1, "domains": 1, "skills": 1,
         "certifications": 1, "summary": 1, "resume_upload_id": 1,
         "availability": 1, "timezone": 1, "preferred_delivery_modes": 1,
         "expected_day_rate": 1, "source_category": 1, "status": 1},
    ).sort("updated_at", -1).limit(limit).to_list(length=limit)
    return {"applications": rows}


@router.get("/internal/agent-trainer-state")
async def internal_agent_trainer_state(
    trainer_id: str = "",
    email: str = "",
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    trainer_id = trainer_id.strip()
    email = email.strip()
    if not trainer_id and not email:
        raise HTTPException(422, "trainer_id or email is required")
    query = {"trainer_id": trainer_id} if trainer_id else {
        "email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}
    }
    trainer = await db["trainers"].find_one(query, {"_id": 0, "trainer_id": 1, "status": 1})
    return {"trainer": trainer or {}}


@router.post("/internal/agent-applications/{owner_user_id}/activate")
async def internal_activate_agent_application(
    owner_user_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    profile = await db["trainer_profiles"].find_one(
        {"owner_user_id": owner_user_id, "source_category": "trainer_registration"}, {"_id": 0},
    )
    if not profile:
        raise HTTPException(404, "Pending trainer application not found")
    current_status = str(profile.get("status") or "").lower()
    if current_status == "active" and profile.get("trainer_id"):
        return {"activated": True, "status": "profile_activated", "trainer_id": profile["trainer_id"]}
    if current_status != "pending_review":
        raise HTTPException(404, "Pending trainer application not found")
    upload_id = str(profile.get("resume_upload_id") or "").strip()
    if not upload_id:
        raise HTTPException(422, "Trainer application has no resume upload")
    upload_result = await request_resume_evidence(
        "GET", f"/api/v1/resume-uploads/internal/uploads/{upload_id}/agent-record",
    )
    upload = upload_result.get("upload") or {}
    if upload.get("source_category") != "trainer_registration":
        raise HTTPException(422, "Resume evidence does not belong to a trainer registration")
    email = str(profile.get("email") or "").strip().lower()
    domains = profile.get("domains") or []
    if not (email and str(profile.get("profile_name") or "").strip() and domains and profile.get("skills")):
        raise HTTPException(422, "Trainer application is missing required profile evidence")
    existing = await db["trainers"].find_one(
        {"email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}},
        {"_id": 0, "trainer_id": 1, "status": 1, "created_at": 1},
    )
    if str((existing or {}).get("status") or "").lower() in {"rejected", "declined"}:
        return {"activated": False, "status": "existing_exclusion_preserved", "trainer_id": existing.get("trainer_id", "")}
    trainer_id = str((existing or {}).get("trainer_id") or upload.get("trainer_id") or f"TR-{uuid.uuid4().hex[:8].upper()}")
    skills = []
    for item in profile.get("skills") or []:
        if isinstance(item, dict):
            skills.extend([str(item.get("name") or "").strip(), *[str(value).strip() for value in item.get("subskills") or []]])
        elif item:
            skills.append(str(item).strip())
    skills = list(dict.fromkeys(item for item in skills if item))
    try:
        experience = float(profile.get("experience_years") or 0)
    except (TypeError, ValueError):
        experience = 0.0
    if not math.isfinite(experience) or not 0 <= experience <= 70:
        experience = 0.0
    now = datetime.utcnow()
    trainer = {
        "trainer_id": trainer_id, "name": str(profile.get("profile_name") or "").strip(), "email": email,
        "experience_years": experience, "linkedin": str(profile.get("linkedin_url") or "").strip(),
        "skills": skills, "technology_category": domains[0], "secondary_categories": domains[1:],
        "certifications": profile.get("certifications") or [], "availability": str(profile.get("availability") or "").strip(),
        "timezone": str(profile.get("timezone") or "").strip(),
        "preferred_delivery_modes": profile.get("preferred_delivery_modes") or [],
        "day_rate": profile.get("expected_day_rate"), "bio": str(profile.get("summary") or "")[:2000],
        "upload_id": upload_id, "resume_upload_id": upload_id, "source_sheet": "trainer_registration",
        "source": "trainer_registration", "category": "trainer_registration", "needs_review": False,
        "resume_evidence_status": "trainer_submitted", "status": str((existing or {}).get("status") or "new"),
        "updated_at": now,
    }
    if not existing:
        trainer["created_at"] = now
    await db["trainers"].update_one({"trainer_id": trainer_id}, {"$set": trainer}, upsert=True)
    await request_resume_evidence(
        "PATCH", f"/api/v1/resume-uploads/internal/uploads/{upload_id}/agent-state",
        json={"set": {"trainer_id": trainer_id}},
    )
    activation = await db["trainer_profiles"].update_one(
        {"owner_user_id": owner_user_id, "status": "pending_review"},
        {"$set": {"status": "active", "trainer_id": trainer_id,
                  "activation_source": "scheduled_automation", "auto_activated_at": now, "updated_at": now}},
    )
    if not activation.matched_count:
        refreshed = await db["trainer_profiles"].find_one(
            {"owner_user_id": owner_user_id, "status": "active", "trainer_id": trainer_id}, {"_id": 1},
        )
        if not refreshed:
            raise HTTPException(409, "Trainer application changed while it was being activated")
    return {"activated": True, "status": "profile_activated", "trainer_id": trainer_id}

CATEGORY_RULES = [
    ("DevOps", ["devops", "docker", "kubernetes", "jenkins", "terraform", "ansible", "ci/cd", "prometheus", "grafana", "helm"]),
    ("Cloud", ["aws", "azure", "gcp", "cloud", "ec2", "s3", "lambda"]),
    ("Data Science", ["data science", "machine learning", "deep learning", "pandas", "numpy", "statistics", "tensorflow", "pytorch"]),
    ("Data Engineering", ["data engineering", "spark", "databricks", "kafka", "airflow", "etl", "bigquery"]),
    ("Cybersecurity", ["cybersecurity", "security", "soc", "siem", "ethical hacking", "vapt"]),
    ("Database", ["sql", "postgresql", "mysql", "mongodb", "oracle", "database"]),
    ("Frontend Development", ["react", "angular", "vue", "html", "css", "redux", "frontend"]),
    ("Backend Development", ["node.js", "node", "express", "django", "flask", "fastapi", "spring boot", "backend", "api"]),
    ("Programming Languages", ["python", "java", "javascript", "typescript", "c++", "c#", "go", "rust"]),
]
EMPTY_CATEGORIES = {"", "-", "unknown", "uncategorised", "uncategorized", "general", "multi-skillset", "not available"}
SKILL_PATTERNS = [
    ("Python", ["python", "python trainer"]),
    ("Java", ["java", "java trainer"]),
    ("JavaScript", ["javascript", "js"]),
    ("TypeScript", ["typescript", "ts"]),
    ("React", ["react", "react.js", "reactjs", "react trainer"]),
    ("Angular", ["angular"]),
    ("Vue.js", ["vue", "vue.js"]),
    ("Node.js", ["node", "node.js", "nodejs"]),
    ("Express.js", ["express", "express.js"]),
    ("MERN Stack", ["mern", "mern stack"]),
    ("MongoDB", ["mongodb", "mongo db"]),
    ("Django", ["django"]),
    ("Flask", ["flask"]),
    ("FastAPI", ["fastapi", "fast api"]),
    ("Spring Boot", ["spring boot"]),
    ("HTML", ["html"]),
    ("CSS", ["css"]),
    ("Redux", ["redux"]),
    ("Next.js", ["next.js", "nextjs"]),
    ("AWS", ["aws", "amazon web services"]),
    ("Azure", ["azure"]),
    ("GCP", ["gcp", "google cloud"]),
    ("Docker", ["docker"]),
    ("Kubernetes", ["kubernetes", "k8s"]),
    ("Jenkins", ["jenkins"]),
    ("Terraform", ["terraform"]),
    ("SQL", ["sql"]),
    ("PostgreSQL", ["postgresql", "postgres"]),
]


class TrainerCreate(BaseModel):
    name: str
    email: Optional[str] = ""
    phone: Optional[str] = ""
    linkedin: Optional[str] = ""
    skills: List[str] = []
    technology_category: Optional[str] = "Multi-Skillset"
    secondary_categories: List[str] = []
    experience_years: Optional[float] = 0
    location: Optional[str] = ""
    day_rate: Optional[float] = None
    bio: Optional[str] = ""
    metadata: Dict[str, Any] = {}


class TrainerUpdate(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    linkedin: Optional[str] = None
    skills: Optional[List[str]] = None
    technology_category: Optional[str] = None
    secondary_categories: Optional[List[str]] = None
    experience_years: Optional[float] = None
    location: Optional[str] = None
    day_rate: Optional[float] = None
    bio: Optional[str] = None
    status: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None


class BulkConfirmAliasRequest(BaseModel):
    upload_ids: List[str] = []
    corrections: Optional[Dict[str, Dict[str, Any]]] = None


class _UploadPart:
    def __init__(self, filename: str, data: bytes, content_type: str = "application/octet-stream"):
        self.filename = filename
        self.data = data
        self.content_type = content_type or "application/octet-stream"


def _oid(doc: dict) -> dict:
    doc["_id"] = str(doc["_id"])
    return doc


def _trainer_public_id(doc: Dict[str, Any]) -> str:
    return _clean_text(doc.get("trainer_id")) or _clean_text(doc.get("_id"))


def _trainer_lookup(identifier: str) -> Dict[str, Any]:
    clauses: List[Dict[str, Any]] = [{"trainer_id": identifier}]
    if ObjectId.is_valid(identifier):
        clauses.append({"_id": ObjectId(identifier)})
    return {"$or": clauses}


def _json_safe(value: Any) -> Any:
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, list):
        return [_json_safe(item) for item in value]
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    return value


def _append_or(query: Dict[str, Any], clauses: List[Dict[str, Any]]) -> None:
    if not clauses:
        return
    existing = query.get("$and", [])
    existing.append({"$or": clauses})
    query["$and"] = existing


def _regex_clause(field: str, value: str) -> Dict[str, Any]:
    return {field: {"$regex": re.escape(value.strip()), "$options": "i"}}


def _location_terms(value: str) -> List[str]:
    text = value.strip()
    lower = text.lower()
    if lower in {"hyd", "hyderbad", "hyderabafd", "hyderabd", "hyderabad"}:
        return ["Hyderabad", "Secunderabad", "hyd"]
    if lower in {"bangalore", "bengaluru"}:
        return ["Bangalore", "Bengaluru"]
    if lower in {"gurgaon", "gurugram"}:
        return ["Gurgaon", "Gurugram"]
    return [text]


def _location_search_clauses(value: str) -> List[Dict[str, Any]]:
    fields = ["location", "resume", "combined_text", "extracted_text", "summary", "bio"]
    return [
        _regex_clause(field, term)
        for term in _location_terms(value)
        for field in fields
        if term
    ]


def _strict_location_search_clauses(value: str) -> List[Dict[str, Any]]:
    return [_regex_clause("location", term) for term in _location_terms(value) if term]


def _compact_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").lower())


async def _domain_terms(value: str) -> List[str]:
    text = value.strip()
    compact = _compact_key(text)
    aliases = {
        "fullstack": ["Full Stack", "Fullstack", "MERN", "MEAN", "React", "Node.js", "Angular"],
        "mern": ["MERN", "MongoDB", "Express", "React", "Node.js", "Full Stack"],
        "mean": ["MEAN", "MongoDB", "Express", "Angular", "Node.js", "Full Stack"],
        "frontend": ["Frontend", "Front End", "React", "Angular", "Vue", "JavaScript"],
        "backend": ["Backend", "Back End", "Node.js", "Python", "Java", "Django", "Spring Boot"],
        "devops": ["DevOps", "Docker", "Kubernetes", "Jenkins", "Terraform"],
    }
    terms = aliases.get(compact, [text])
    for doc in await get_curriculum_domain_terms():
        toc = doc.get("toc") if isinstance(doc.get("toc"), dict) else {}
        doc_terms = [
            doc.get("domain"),
            doc.get("key"),
            doc.get("name"),
            toc.get("domain"),
            toc.get("key"),
            toc.get("name"),
            *(doc.get("aliases") or []),
            *(toc.get("aliases") or []),
        ]
        cleaned = [_clean_text(term) for term in doc_terms]
        if compact in {_compact_key(term) for term in cleaned if term}:
            terms.extend(cleaned)
    return _unique_list(terms)


async def _domain_search_clauses(db: AsyncIOMotorDatabase, value: str) -> List[Dict[str, Any]]:
    fields = [
        "technology_category", "primary_category", "category", "domain",
        "secondary_categories", "skills", "technologies",
        "resume", "combined_text", "extracted_text", "summary", "bio",
        "role_designation",
    ]
    terms = await _domain_terms(value)
    return [
        _regex_clause(field, term)
        for term in terms
        for field in fields
        if term
    ]


def _experience_range(value: str) -> Optional[Dict[str, Any]]:
    if not value:
        return None
    text = value.strip().lower()
    if "-" in text:
        left, right = text.split("-", 1)
        try:
            return {"$gte": float(left), "$lte": float(right)}
        except ValueError:
            return None
    if text.endswith("+"):
        try:
            return {"$gte": float(text[:-1])}
        except ValueError:
            return None
    try:
        return {"$gte": float(text)}
    except ValueError:
        return None


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in {"", "-", "--", "unknown", "n/a", "na", "none", "null", "not available", "not specified"}:
        return ""
    return text


def _clean_list(value: Any) -> List[str]:
    if isinstance(value, list):
        raw_items = value
    elif value:
        raw_items = re.split(r"[,;\n]", str(value))
    else:
        raw_items = []
    seen = set()
    items = []
    for item in raw_items:
        text = _clean_text(item)
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            items.append(text)
    return items


def _unique_list(values: List[str]) -> List[str]:
    seen = set()
    items = []
    for value in values:
        text = _clean_text(value)
        key = text.lower()
        if text and key not in seen:
            seen.add(key)
            items.append(text)
    return items


def _has_skill_alias(text: str, alias: str) -> bool:
    pattern = rf"(^|[^a-z0-9+#.]){re.escape(alias)}($|[^a-z0-9+#.])"
    return re.search(pattern, text, re.IGNORECASE) is not None


def _searchable_text(trainer: Dict[str, Any]) -> str:
    return " ".join([
        _clean_text(trainer.get("name")),
        _clean_text(trainer.get("primary_category")),
        _clean_text(trainer.get("technology_category")),
        _clean_text(trainer.get("category")),
        _clean_text(trainer.get("domain")),
        _clean_text(trainer.get("role_designation")),
        _clean_text(trainer.get("technologies")),
        _clean_text(trainer.get("summary")),
        _clean_text(trainer.get("bio")),
        _clean_text(trainer.get("resume")),
        " ".join(_clean_list(trainer.get("skills"))),
        " ".join(_clean_list(trainer.get("secondary_categories"))),
        " ".join(_clean_list(trainer.get("specialisation_tags") or trainer.get("specialty_tags"))),
    ]).lower()


def _detected_skills_from_text(text: str) -> List[str]:
    matches = [
        skill
        for skill, aliases in SKILL_PATTERNS
        if any(_has_skill_alias(text, alias) for alias in aliases)
    ]
    if "MERN Stack" in matches:
        matches.extend(["MongoDB", "Express.js", "React", "Node.js", "JavaScript"])
    return _unique_list(matches)


def _all_skills(trainer: Dict[str, Any]) -> List[str]:
    return _unique_list(_clean_list(trainer.get("skills")) + _detected_skills_from_text(_searchable_text(trainer)))


def _safe_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        match = re.search(r"(\d+(?:\.\d+)?)", str(value or ""))
        return float(match.group(1)) if match else 0.0


def _infer_category(trainer: Dict[str, Any]) -> str:
    for key in ("primary_category", "technology_category", "category", "domain"):
        text = _clean_text(trainer.get(key))
        if text and text.lower() not in EMPTY_CATEGORIES:
            return text

    skills = _all_skills(trainer)
    haystack = _searchable_text(trainer)
    has_frontend = any(keyword in haystack for keyword in ["react", "angular", "vue", "javascript", "typescript", "html", "css"])
    has_backend = any(keyword in haystack for keyword in ["python", "java", "node", "django", "flask", "fastapi", "spring boot", "api"])
    if has_frontend and has_backend:
        return "Full Stack"

    matches = []
    for category, keywords in CATEGORY_RULES:
        count = sum(1 for keyword in keywords if keyword in haystack)
        if count:
            matches.append((count, category))
    if matches:
        matches.sort(reverse=True)
        return matches[0][1]
    return "Software Development" if skills else ""


def _normalise_score(value: Any) -> float:
    number = _safe_float(value)
    if number <= 0:
        return 0
    if number <= 1:
        return number * 100
    if number <= 5:
        return number * 20
    return min(100, number)


def _experience_years(trainer: Dict[str, Any]) -> float:
    years = _safe_float(trainer.get("experience_years"))
    if years:
        return years
    raw = _clean_text(trainer.get("experience_raw") or trainer.get("experience") or trainer.get("total_experience"))
    match = re.search(r"(\d+(?:\.\d+)?)\+?\s*(?:years?|yrs?)", raw, re.IGNORECASE)
    return float(match.group(1)) if match else 0.0


def _profile_score(trainer: Dict[str, Any], category: str) -> int:
    skills = _all_skills(trainer)
    certs = _clean_list(trainer.get("certifications"))
    clients = _clean_list(trainer.get("past_clients"))
    years = _experience_years(trainer)
    inferred = 30 if skills else 0
    inferred += min(25, len(skills) * 4)
    inferred += 12 if category else 0
    inferred += 6 if _clean_text(trainer.get("name")) else 0
    inferred += min(12, sum(1 for key in ("email", "phone", "linkedin") if _clean_text(trainer.get(key))) * 4)
    inferred += min(15, round(years * 2.5))
    inferred += 4 if _clean_text(trainer.get("location")) else 0
    inferred += 7 if _clean_text(trainer.get("summary") or trainer.get("bio") or trainer.get("resume")) else 0
    inferred += min(7, len(certs) * 3)
    inferred += min(4, len(clients) * 2)
    inferred += 3 if _safe_float(trainer.get("training_count")) else 0
    explicit = max(_normalise_score(trainer.get(key)) for key in (
        "profile_score", "resume_rank_score", "overall_score", "match_score", "fit_score", "confidence_score", "confidence"
    ))
    return max(0, min(100, round(max(inferred, explicit))))


def _profile_breakdown(trainer: Dict[str, Any], category: str) -> Dict[str, Dict[str, int]]:
    existing = trainer.get("score_breakdown")
    existing = existing if isinstance(existing, dict) else {}
    skills = _all_skills(trainer)
    certs = _clean_list(trainer.get("certifications"))
    years = _experience_years(trainer)
    fallback = {
        "technology": {"score": 35 if category else 0, "max": 35},
        "skills": {"score": min(25, len(skills) * 4 + (1 if _clean_text(trainer.get("technologies")) else 0)), "max": 25},
        "experience": {"score": min(15, round(years * 2.5)), "max": 15},
        "certifications": {"score": min(10, len(certs) * 5), "max": 10},
        "location": {"score": 10 if _clean_text(trainer.get("location")) else 0, "max": 10},
    }
    merged: Dict[str, Dict[str, int]] = {}
    for key, fallback_item in fallback.items():
        current = existing.get(key) if isinstance(existing.get(key), dict) else {}
        current_score = _safe_float(current.get("score"))
        fallback_score = _safe_float(fallback_item.get("score"))
        current_max = _safe_float(current.get("max"))
        if not current_max or fallback_score > current_score:
            merged[key] = fallback_item
        else:
            merged[key] = {"score": round(current_score), "max": round(current_max)}
    return merged


def _enrich_trainer_profile(doc: Dict[str, Any]) -> Dict[str, Any]:
    trainer = dict(doc)
    public_id = _trainer_public_id(trainer)
    if public_id:
        trainer["trainer_id"] = public_id
    skills = _all_skills(trainer)
    if skills:
        trainer["skills"] = skills
    category = _infer_category(trainer)
    if category:
        for key in ("primary_category", "technology_category", "domain"):
            if not _clean_text(trainer.get(key)):
                trainer[key] = category
    score = _profile_score(trainer, category)
    if not _normalise_score(trainer.get("profile_score")):
        trainer["profile_score"] = score
    if not _normalise_score(trainer.get("resume_rank_score")):
        trainer["resume_rank_score"] = score
    trainer["score_breakdown"] = _profile_breakdown(trainer, category)
    if not _clean_text(trainer.get("technologies")) and skills:
        trainer["technologies"] = ", ".join(skills)
    return trainer


STOP_WORDS = {
    "find", "show", "need", "want", "trainer", "trainers", "with", "for", "and", "or", "the",
    "a", "an", "in", "on", "at", "to", "of", "who", "has", "have", "available", "availability",
    "experience", "years", "year", "yrs", "yr", "next", "week", "this", "month",
}


def _semantic_query_intent(query: str) -> Dict[str, Any]:
    text = _clean_text(query)
    lower = text.lower()
    skills = _detected_skills_from_text(lower)
    for category, keywords in CATEGORY_RULES:
        if any(keyword in lower for keyword in keywords):
            skills.append(category)
    exp_match = re.search(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?)", lower)
    min_experience = float(exp_match.group(1)) if exp_match and ("+" in exp_match.group(0) or "minimum" in lower or "at least" in lower) else 0.0
    locations = []
    loc_match = re.search(r"\b(?:in|from|near|around)\s+([a-zA-Z ]{2,40})(?:\s+with|\s+for|\s+available|$)", lower)
    if loc_match:
        locations = [loc_match.group(1).strip()]
    availability_terms = []
    if "next week" in lower:
        availability_terms.append("next week")
    if "weekend" in lower or "saturday" in lower or "sunday" in lower:
        availability_terms.append("weekend")
    if "online" in lower or "remote" in lower:
        availability_terms.append("online")
    if "offline" in lower or "classroom" in lower:
        availability_terms.append("offline")
    tokens = [
        token for token in re.findall(r"[a-z0-9+#.]{2,}", lower)
        if token not in STOP_WORDS and not token.isdigit()
    ]
    return {
        "query": text,
        "skills": _unique_list(skills),
        "min_experience": min_experience,
        "locations": _unique_list(locations),
        "availability_terms": _unique_list(availability_terms),
        "keywords": _unique_list(tokens),
    }


def _term_hits(text: str, terms: List[str]) -> List[str]:
    return [term for term in terms if term and _has_skill_alias(text, term.lower())]


def _semantic_score(trainer: Dict[str, Any], intent: Dict[str, Any]) -> Dict[str, Any]:
    searchable = _searchable_text(trainer)
    skills = intent.get("skills") or []
    keywords = intent.get("keywords") or []
    locations = intent.get("locations") or []
    availability_terms = intent.get("availability_terms") or []
    years = _experience_years(trainer)
    profile_score = _profile_score(trainer, _infer_category(trainer))

    matched_skills = _term_hits(searchable, skills)
    keyword_hits = _term_hits(searchable, keywords)
    location_hits = [loc for loc in locations if any(term.lower() in searchable for term in _location_terms(loc))]
    availability_hits = [term for term in availability_terms if term in searchable]

    score = min(45, len(matched_skills) * 18)
    score += min(20, len(keyword_hits) * 3)
    if intent.get("min_experience"):
        if years >= intent["min_experience"]:
            score += 20
        elif years:
            score += max(0, 12 - int((intent["min_experience"] - years) * 3))
    elif years:
        score += min(10, int(years))
    if locations:
        score += 12 if location_hits else 0
    if availability_terms:
        score += 10 if availability_hits else 3
    score += min(15, round(profile_score * 0.15))

    reasons = []
    if matched_skills:
        reasons.append(f"Matched skills: {', '.join(matched_skills[:5])}")
    if years:
        reasons.append(f"Experience found: {years:g}+ years")
    if location_hits:
        reasons.append(f"Location match: {', '.join(location_hits)}")
    if availability_hits:
        reasons.append(f"Availability signal: {', '.join(availability_hits)}")
    if keyword_hits:
        reasons.append(f"Profile keyword matches: {', '.join(keyword_hits[:6])}")
    if not reasons:
        reasons.append("Weak semantic match from profile text and existing trainer score.")

    missing = []
    missing_skills = [skill for skill in skills if skill not in matched_skills]
    if missing_skills:
        missing.append(f"Could not confirm: {', '.join(missing_skills[:4])}")
    if intent.get("min_experience") and not years:
        missing.append("Experience years not captured")
    if availability_terms and not availability_hits:
        missing.append("Availability is not confirmed in profile")
    if locations and not location_hits:
        missing.append("Location not confirmed")

    return {
        "semantic_score": max(0, min(100, round(score))),
        "matched_skills": matched_skills,
        "keyword_hits": keyword_hits[:8],
        "reasons": reasons[:6],
        "missing": missing[:5],
    }


async def _domain_rows(db: AsyncIOMotorDatabase) -> List[Dict[str, Any]]:
    counts: Dict[str, int] = {}
    fields = {
        "technology_category": 1,
        "primary_category": 1,
        "category": 1,
        "domain": 1,
        "secondary_categories": 1,
    }
    async for trainer in db.trainers.find({}, fields):
        values: List[Any] = [
            trainer.get("technology_category"),
            trainer.get("primary_category"),
            trainer.get("category"),
            trainer.get("domain"),
        ]
        secondary = trainer.get("secondary_categories")
        if isinstance(secondary, list):
            values.extend(secondary)
        elif secondary:
            values.append(secondary)
        for value in values:
            text = str(value or "").strip()
            if text:
                counts[text] = counts.get(text, 0) + 1
    return [
        {"domain": domain, "count": count}
        for domain, count in sorted(counts.items(), key=lambda item: (-item[1], item[0].lower()))
    ]


def _upload_result(filename: str, response_data: Dict[str, Any]) -> Dict[str, Any]:
    profile = response_data.get("profile") or response_data.get("extracted_data") or {}
    return _json_safe({
        "success": bool(response_data.get("success", True)),
        "filename": filename,
        "upload_id": response_data.get("upload_id"),
        "trainer_id": response_data.get("trainer_id"),
        "action": response_data.get("action"),
        "duplicate": bool(response_data.get("duplicate", False)),
        "extraction_source": profile.get("extraction_method") or response_data.get("extraction_source") or "document_service",
        # Do not present a model/regex extraction as 95% accurate by default.
        "confidence_score": profile.get("confidence_score"),
        **profile,
    })


async def _post_to_document_service(part: _UploadPart) -> Dict[str, Any]:
    import httpx

    settings = get_settings()
    base_url = settings.DOCUMENT_SERVICE_URL.rstrip("/")
    if base_url.startswith("https://document-service:8006"):
        base_url = base_url.replace("https://", "http://", 1)

    last_error = ""
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            response = await client.post(
                f"{base_url}/api/v1/documents/resume/upload",
                files={"file": (part.filename, part.data, part.content_type)},
            )
        if response.status_code < 400:
            return response.json()
        # Document service returned an HTTP error (reachable but processing failed).
        try:
            return response.json()
        except Exception:
            raise HTTPException(response.status_code, f"Document service upload failed: {response.text[:300]}")
    except Exception as exc:
        last_error = str(exc)
    raise HTTPException(502, f"Document service upload failed: {last_error}")
    # All attempts failed due to connection errors.
    raise HTTPException(502, f"Document service upload failed: {last_error}")


def _expand_zip_upload(filename: str, data: bytes) -> List[_UploadPart]:
    parts: List[_UploadPart] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                inner_name = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
                lower = inner_name.lower()
                if not lower.endswith((".pdf", ".docx")):
                    continue
                content_type = (
                    "application/pdf"
                    if lower.endswith(".pdf")
                    else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                )
                parts.append(_UploadPart(inner_name, archive.read(info), content_type))
    except zipfile.BadZipFile as exc:
        raise HTTPException(400, f"{filename} is not a valid ZIP file") from exc
    return parts


@router.get("")
async def list_trainers(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=1000),
    limit: Optional[int] = Query(None, ge=1, le=1000),
    search: Optional[str] = None,
    category: Optional[str] = None,
    domain: Optional[str] = None,
    industry: Optional[str] = None,
    location: Optional[str] = None,
    certification: Optional[str] = None,
    commercial_max: Optional[float] = None,
    strict_location: bool = Query(False),
    experience: Optional[str] = None,
    status: Optional[str] = None,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if limit is not None:
        page_size = limit
    query: dict = {}
    if status:
        query["status"] = status
    if category:
        _append_or(query, [
            _regex_clause("technology_category", category),
            _regex_clause("primary_category", category),
            _regex_clause("category", category),
        ])
    if domain:
        _append_or(query, await _domain_search_clauses(db, domain))
    if industry:
        _append_or(query, [
            _regex_clause("industry_focus", industry),
            _regex_clause("past_clients", industry),
        ])
    if location:
        _append_or(query, _strict_location_search_clauses(location) if strict_location else _location_search_clauses(location))
    if certification:
        _append_or(query, [
            _regex_clause(field, certification)
            for field in ("certifications", "resume", "extracted_text", "summary", "bio")
        ])
    if commercial_max is not None:
        if commercial_max < 0:
            raise HTTPException(422, "commercial_max must be non-negative")
        _append_or(query, [
            {field: {"$lte": commercial_max}}
            for field in ("day_rate", "expected_day_rate", "commercial_amount", "commercial_rate", "rate_per_day", "per_day_rate")
        ])
    exp_query = _experience_range(experience or "")
    if exp_query:
        query["experience_years"] = exp_query
    if search:
        _append_or(query, [
            {"name": {"$regex": search, "$options": "i"}},
            {"email": {"$regex": search, "$options": "i"}},
            {"skills": {"$regex": search, "$options": "i"}},
            {"technology_category": {"$regex": search, "$options": "i"}},
            {"primary_category": {"$regex": search, "$options": "i"}},
            {"domain": {"$regex": search, "$options": "i"}},
        ])
    skip = (page - 1) * page_size
    sort_fields = [
        ("resume_rank_score", -1),
        ("profile_score", -1),
        ("trainer_rating", -1),
        ("created_at", -1),
    ] if strict_location else [("created_at", -1)]
    sort_spec = dict(sort_fields)
    result = await db.trainers.aggregate([
        {"$match": query},
        {"$addFields": {"_trainer_identity_key": trainer_identity_key_expression()}},
        {"$sort": sort_spec},
        {"$group": {"_id": "$_trainer_identity_key", "trainer": {"$first": "$$ROOT"}}},
        {"$replaceRoot": {"newRoot": "$trainer"}},
        {"$sort": sort_spec},
        {"$facet": {
            "items": [
                {"$skip": skip},
                {"$limit": page_size},
                {"$project": {"resume": 0, "combined_text": 0, "_trainer_identity_key": 0}},
            ],
            "total": [{"$count": "value"}],
        }},
    ]).to_list(length=1)
    page_result = result[0] if result else {"items": [], "total": []}
    total = int(page_result.get("total", [{}])[0].get("value", 0)) if page_result.get("total") else 0
    items = [_enrich_trainer_profile(_oid(d)) for d in page_result.get("items", [])]
    return {"items": items, "total": total, "page": page, "page_size": page_size, "pages": max(1, (total + page_size - 1) // page_size)}


@router.post("", status_code=201)
async def create_trainer(
    payload: TrainerCreate,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    import uuid
    now = datetime.utcnow()
    doc = payload.model_dump()
    doc.update({
        "trainer_id": f"TR-{uuid.uuid4().hex[:8].upper()}",
        "status": "new",
        "source": "manual",
        "created_at": now,
        "updated_at": now,
    })
    result = await db.trainers.insert_one(doc)
    created = await db.trainers.find_one({"_id": result.inserted_id}, {"resume": 0, "combined_text": 0})
    return _enrich_trainer_profile(_oid(created))


@router.get("/categories")
async def list_trainer_categories(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Return all distinct primary technology categories."""
    pipeline = [
        {"$group": {"_id": "$technology_category", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$match": {"_id": {"$ne": None}}},
    ]
    categories = [{"category": r["_id"], "count": r["count"]} async for r in db.trainers.aggregate(pipeline)]
    return {"success": True, "categories": categories}


@router.get("/domains")
async def list_trainer_domains(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Return all distinct domains across trainers."""
    return {"success": True, "domains": await _domain_rows(db)}


@router.get("/industries")
async def list_trainer_industries(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Return all distinct industries from trainer profiles."""
    pipeline = [
        {"$group": {"_id": "$industry_focus", "count": {"$sum": 1}}},
        {"$match": {"_id": {"$ne": None, "$ne": []}}},
        {"$sort": {"count": -1}},
    ]
    industries = [{"industry": r["_id"], "count": r["count"]} async for r in db.trainers.aggregate(pipeline)]
    return {"success": True, "industries": industries}


@router.get("/semantic-search")
async def semantic_trainer_search(
    q: str = Query(..., min_length=2),
    limit: int = Query(10, ge=1, le=50),
    domain: Optional[str] = None,
    location: Optional[str] = None,
    certification: Optional[str] = None,
    commercial_max: Optional[float] = None,
    experience: Optional[str] = None,
    category: Optional[str] = None,
    industry: Optional[str] = None,
    status: Optional[str] = None,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    intent = _semantic_query_intent(q)
    candidate_query: Dict[str, Any] = {}
    candidate_terms = intent["skills"] + intent["keywords"][:8] + intent["locations"]
    if candidate_terms:
        fields = [
            "name", "email", "skills", "technology_category", "primary_category", "category", "domain",
            "location", "summary", "bio", "resume", "combined_text", "extracted_text", "technologies",
            "role_designation", "secondary_categories",
        ]
        candidate_query["$or"] = [
            _regex_clause(field, term)
            for field in fields
            for term in candidate_terms
            if term
        ]
    if domain:
        _append_or(candidate_query, await _domain_search_clauses(db, domain))
    if category:
        _append_or(candidate_query, [
            _regex_clause(field, category)
            for field in ("technology_category", "primary_category", "category")
        ])
    if industry:
        _append_or(candidate_query, [
            _regex_clause(field, industry)
            for field in ("industry_focus", "past_clients")
        ])
    if status:
        candidate_query["status"] = status
    if location:
        _append_or(candidate_query, _location_search_clauses(location))
    if certification:
        _append_or(candidate_query, [
            _regex_clause(field, certification)
            for field in ("certifications", "resume", "extracted_text", "summary", "bio")
        ])
    if commercial_max is not None:
        if commercial_max < 0:
            raise HTTPException(422, "commercial_max must be non-negative")
        _append_or(candidate_query, [
            {field: {"$lte": commercial_max}}
            for field in ("day_rate", "expected_day_rate", "commercial_amount", "commercial_rate", "rate_per_day", "per_day_rate")
        ])
    experience_query = _experience_range(experience or "")
    if experience_query:
        candidate_query["experience_years"] = experience_query

    projection = {"combined_text": 0}
    cursor = db.trainers.find(candidate_query, projection).sort([("profile_score", -1), ("resume_rank_score", -1), ("created_at", -1)]).limit(500)
    ranked = []
    async for doc in cursor:
        trainer = _enrich_trainer_profile(_oid(doc))
        match = _semantic_score(trainer, intent)
        if match["semantic_score"] <= 0:
            continue
        trainer.update(match)
        ranked.append(trainer)

    ranked.sort(key=lambda item: (item.get("semantic_score", 0), item.get("profile_score", 0)), reverse=True)
    top_items = ranked[:limit]
    return {
        "success": True,
        "query": q,
        "intent": intent,
        "items": top_items,
        "total": len(ranked),
        "retrieval": "local_profile_rag",
    }


@router.get("/{trainer_id}")
async def get_trainer(trainer_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    doc = await db.trainers.find_one(
        _trainer_lookup(trainer_id),
        {"combined_text": 0},
    )
    if not doc:
        raise HTTPException(404, "Trainer not found")
    return _enrich_trainer_profile(_oid(doc))


@router.patch("/{trainer_id}")
async def update_trainer(
    trainer_id: str,
    payload: TrainerUpdate,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    data = {k: v for k, v in payload.model_dump().items() if v is not None}
    if not data:
        raise HTTPException(400, "No fields to update")
    data["updated_at"] = datetime.utcnow()
    result = await db.trainers.update_one(_trainer_lookup(trainer_id), {"$set": data})
    if result.matched_count == 0:
        raise HTTPException(404, "Trainer not found")
    doc = await db.trainers.find_one(_trainer_lookup(trainer_id), {"resume": 0, "combined_text": 0})
    return _enrich_trainer_profile(_oid(doc))


@router.delete("/{trainer_id}", status_code=204)
async def delete_trainer(trainer_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    result = await db.trainers.delete_one(_trainer_lookup(trainer_id))
    if result.deleted_count == 0:
        raise HTTPException(404, "Trainer not found")



# ─── Extra discovery endpoints ────────────────────────────────────────────────

@router.get("/categories")
async def list_trainer_categories(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Return all distinct primary technology categories."""
    pipeline = [
        {"$group": {"_id": "$technology_category", "count": {"$sum": 1}}},
        {"$sort": {"count": -1}},
        {"$match": {"_id": {"$ne": None}}},
    ]
    categories = [{"category": r["_id"], "count": r["count"]} async for r in db.trainers.aggregate(pipeline)]
    return {"success": True, "categories": categories}


@router.get("/domains")
async def list_trainer_domains(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Return all distinct domains across trainers."""
    return {"success": True, "domains": await _domain_rows(db)}


@router.get("/industries")
async def list_trainer_industries(db: AsyncIOMotorDatabase = Depends(get_db)):
    """Return all distinct industries from trainer profiles."""
    pipeline = [
        {"$group": {"_id": "$industry_focus", "count": {"$sum": 1}}},
        {"$match": {"_id": {"$ne": None, "$ne": []}}},
        {"$sort": {"count": -1}},
    ]
    industries = [{"industry": r["_id"], "count": r["count"]} async for r in db.trainers.aggregate(pipeline)]
    return {"success": True, "industries": industries}


@router.get("/categorise-jobs/{job_id}")
async def get_categorise_job(job_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    """Get the status of a bulk categorisation job."""
    from app.config import get_settings
    from app.config import get_settings
    cfg = get_settings()
    # Check in-memory job registry (imported lazily to avoid circular import)
    try:
        import sys
        job = sys.modules.get("_categorise_jobs", {}).get(job_id)
    except Exception:
        job = None
    if not job:
        doc = await db["categorise_jobs"].find_one({"job_id": job_id}, {"_id": 0})
        if not doc:
            raise HTTPException(404, "Categorisation job not found")
        return {"success": True, "job": doc}
    return {"success": True, "job": job}


@router.post("/categorise-all")
async def categorise_all_trainers(
    limit: int = 50,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Trigger bulk AI categorisation for all uncategorised trainers via intelligence-service."""
    import uuid, httpx
    from datetime import datetime
    job_id = f"CAT-{uuid.uuid4().hex[:10].upper()}"
    now = datetime.utcnow()
    await db["categorise_jobs"].insert_one({
        "job_id": job_id, "status": "queued", "limit": limit,
        "created_at": now, "updated_at": now,
    })
    # Delegate to intelligence-service
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(
                "http://intelligence-service:8005/api/v1/intelligence/categorise/bulk",
                json={"limit": limit, "dry_run": False},
            )
        await db["categorise_jobs"].update_one(
            {"job_id": job_id},
            {"$set": {"status": "dispatched", "updated_at": datetime.utcnow()}},
        )
    except Exception as exc:
        await db["categorise_jobs"].update_one(
            {"job_id": job_id},
            {"$set": {"status": "dispatch_failed", "error": str(exc), "updated_at": datetime.utcnow()}},
        )
    return {"success": True, "job_id": job_id, "status": "dispatched", "limit": limit}


@router.post("/{trainer_id}/categorise")
async def categorise_single_trainer(trainer_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    """Trigger AI categorisation for a single trainer via intelligence-service."""
    import httpx
    trainer_doc = await db.trainers.find_one(_trainer_lookup(trainer_id))
    trainer = _json_safe(trainer_doc) if trainer_doc else None
    if not trainer:
        raise HTTPException(404, "Trainer not found")
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            r = await client.post(
                "http://intelligence-service:8005/api/v1/intelligence/categorise",
                json={"trainer_id": trainer_id, "trainer": trainer, "save": True},
            )
        if r.status_code < 400:
            return r.json()
        raise HTTPException(502, f"Intelligence service error: {r.text[:200]}")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, str(exc)) from exc



# ─── /trainers aliases for resume-upload endpoints ────────────────────────────
# The monolith exposes these under /trainers/* — microservice canonical path is
# /resume-uploads/* but we also serve them here for drop-in compatibility.

@router.post("/upload-resume")
async def upload_resume_alias(
    request: Request,
    confirm: bool = Query(False),
):
    """Frontend-compatible alias: accepts file/files fields and optional ZIPs."""
    form = await request.form()
    raw_files = []
    for field_name in ("file", "files"):
        raw_files.extend(form.getlist(field_name))

    upload_parts: List[_UploadPart] = []
    archive_count = 0
    for item in raw_files:
        if not hasattr(item, "filename") or not hasattr(item, "read"):
            continue
        filename = item.filename or "resume"
        data = await item.read()
        if filename.lower().endswith(".zip"):
            archive_count += 1
            upload_parts.extend(_expand_zip_upload(filename, data))
            continue
        upload_parts.append(_UploadPart(filename, data, item.content_type or "application/octet-stream"))

    if not upload_parts:
        raise HTTPException(400, "Upload at least one PDF, DOCX, or ZIP containing resumes.")

    results: List[Dict[str, Any]] = []
    for part in upload_parts:
        try:
            response_data = await _post_to_document_service(part)
            result = _upload_result(part.filename, response_data)
            if confirm and result.get("upload_id"):
                confirmed = await request_resume_evidence(
                    "POST",
                    f"/api/v1/resume-uploads/confirm-resume/{result['upload_id']}",
                    json={"upload_id": result["upload_id"]},
                )
                result.update(confirmed)
            results.append(result)
        except Exception as exc:
            results.append({
                "success": False,
                "filename": part.filename,
                "error": str(getattr(exc, "detail", None) or exc),
            })

    success_count = sum(1 for item in results if item.get("success"))
    error_count = len(results) - success_count
    inserted = sum(1 for item in results if item.get("success") and item.get("action") == "inserted")
    updated = sum(1 for item in results if item.get("success") and item.get("action") == "updated")
    response: Dict[str, Any] = {
        "success": error_count == 0,
        "results": results,
        "success_count": success_count,
        "error_count": error_count,
        "saved_count": success_count if confirm else 0,
        "inserted": inserted,
        "updated": updated,
        "archive_count": archive_count,
        "archive_resume_count": len(upload_parts) if archive_count else 0,
    }
    if len(results) == 1:
        response.update(results[0])
    return _json_safe(response)


@router.get("/resume-status/{upload_id}")
async def trainer_resume_status_alias(upload_id: str):
    """Alias: GET /resume-uploads/resume-status/{upload_id}."""
    return await request_resume_evidence(
        "GET", f"/api/v1/resume-uploads/resume-status/{upload_id}"
    )


@router.get("/by-upload/{upload_id}")
async def trainer_by_upload_alias(upload_id: str):
    """Alias: GET /resume-uploads/by-upload/{upload_id}."""
    return await request_resume_evidence(
        "GET", f"/api/v1/resume-uploads/by-upload/{upload_id}"
    )


@router.post("/confirm-resume/{upload_id}")
async def confirm_resume_alias(upload_id: str):
    """Apply the extracted preview and confirm it in one operation."""
    return await request_resume_evidence(
        "POST",
        f"/api/v1/resume-uploads/confirm-resume/{upload_id}",
        json={"upload_id": upload_id},
    )


@router.post("/confirm-resumes")
async def confirm_resumes_alias(
    payload: BulkConfirmAliasRequest,
):
    """Alias: POST /resume-uploads/confirm-resumes."""
    confirmed = 0
    failed = []
    inserted = updated = 0
    corrections = payload.corrections or {}
    for uid in payload.upload_ids:
        try:
            result = await request_resume_evidence(
                "POST",
                f"/api/v1/resume-uploads/confirm-resume/{uid}",
                json={"upload_id": uid, "corrections": corrections.get(uid) or None},
            )
            confirmed += 1
            inserted += result.get("action") == "inserted"
            updated += result.get("action") == "updated"
        except HTTPException as exc:
            failed.append({"upload_id": uid, "error": str(exc.detail)})
    return {
        "success": not failed,
        "confirmed": confirmed,
        "total": len(payload.upload_ids),
        "saved_count": confirmed,
        "inserted": inserted,
        "updated": updated,
        "failed": failed,
        "error_count": len(failed),
    }
