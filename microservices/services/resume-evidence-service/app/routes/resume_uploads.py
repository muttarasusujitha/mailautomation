"""Resume uploads — list, get status, delete, confirm previews."""
import logging
import asyncio
import hmac
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from bson import ObjectId
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import Response
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

from shared.database.service import get_db
from shared.object_storage import delete_object, download_bytes
from app.config import get_settings

router = APIRouter()
logger = logging.getLogger(__name__)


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
    collection = db["resume_uploads"]
    return {
        "total": await collection.count_documents({}),
        "since": await collection.count_documents({"created_at": {"$gte": since}}),
    }


@router.post("/internal/uploads", status_code=201)
async def internal_register_upload(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Persist parsed resume metadata owned by resume-evidence-service."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    upload_id = str(payload.get("upload_id") or "").strip()
    filename = str(payload.get("filename") or "").strip()
    profile = payload.get("profile")
    if not upload_id or len(upload_id) > 80 or not filename or len(filename) > 240 or not isinstance(profile, dict):
        raise HTTPException(422, "Upload identity, filename, and extracted profile are required")
    existing_upload = await db["resume_uploads"].find_one({"upload_id": upload_id}, {"_id": 0})
    if existing_upload:
        return {
            "success": True,
            "action": "updated" if existing_upload.get("matched_existing_trainer") else "inserted",
            "trainer_id": existing_upload.get("trainer_id", ""),
            "upload_id": upload_id,
            "duplicate": bool(existing_upload.get("matched_existing_trainer")),
            "processing_status": existing_upload.get("processing_status", "extracted"),
            "profile": {key: value for key, value in (existing_upload.get("extracted_data") or {}).items()
                        if key not in {"resume", "combined_text"}},
        }

    trainer_id = ""
    normalized_email = str(profile.get("email") or "").strip().lower()
    if normalized_email:
        resolved = await _trainer_request(
            "GET", "/api/v1/trainers/internal/by-email", params={"email": normalized_email}
        )
        trainer_id = str(resolved.get("trainer_id") or "")
    matched_existing = bool(trainer_id)
    if not trainer_id:
        import uuid
        trainer_id = f"TR-{uuid.uuid4().hex[:8].upper()}"

    try:
        file_size = int(payload.get("file_size") or 0)
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, "file_size must be a non-negative integer") from exc
    if file_size < 0:
        raise HTTPException(422, "file_size must be a non-negative integer")

    now = datetime.utcnow()
    record = {
        "upload_id": upload_id,
        "trainer_id": trainer_id,
        "filename": filename,
        "content_type": str(payload.get("content_type") or "application/octet-stream")[:160],
        "original_file_s3_bucket": str(payload.get("s3_bucket") or "")[:255],
        "original_file_s3_key": str(payload.get("s3_key") or "")[:1024],
        "original_file_size": file_size,
        "original_file_preserved": True,
        "processing_status": "extracted",
        "needs_review": True,
        "matched_existing_trainer": matched_existing,
        "extracted_data": profile,
        "extracted_text": str(payload.get("extracted_text") or "")[:50000],
        "created_at": now,
        "updated_at": now,
    }
    await db["resume_uploads"].insert_one(record)
    return {
        "success": True,
        "action": "updated" if matched_existing else "inserted",
        "trainer_id": trainer_id,
        "upload_id": upload_id,
        "duplicate": matched_existing,
        "processing_status": "extracted",
        "profile": {key: value for key, value in profile.items() if key not in {"resume", "combined_text"}},
    }


@router.get("/internal/uploads/{upload_id}")
async def internal_upload_by_id(
    upload_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    upload = await db["resume_uploads"].find_one(
        {"upload_id": upload_id}, {"_id": 0, "original_file": 0}
    )
    if not upload:
        raise HTTPException(404, "Resume upload not found")
    return {"upload": _json_safe(upload)}


@router.get("/internal/uploads")
async def internal_list_uploads(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = None,
    domain: str | None = None,
    trainer_id: str | None = None,
    include_file_metadata: bool = False,
    exclude_trainer_registration: bool = True,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    query: Dict[str, Any] = {}
    if exclude_trainer_registration:
        query["source_category"] = {"$ne": "trainer_registration"}
    if status:
        query["processing_status"] = status
    if trainer_id:
        query["trainer_id"] = trainer_id.strip()
    if domain:
        import re
        pattern = re.escape(domain.strip())
        query["$or"] = [
            {f"extracted_data.{field}": {"$regex": pattern, "$options": "i"}}
            for field in ("technology_category", "primary_category", "category", "domain", "secondary_categories", "skills", "technologies")
        ]
    collection = db["resume_uploads"]
    total = await collection.count_documents(query)
    projection = {"_id": 0, "original_file": 0}
    if not include_file_metadata:
        projection.update({"extracted_text": 0, "original_file_s3_bucket": 0, "original_file_s3_key": 0})
    cursor = collection.find(query, projection).sort("created_at", -1).skip((page - 1) * page_size).limit(page_size)
    uploads = [_json_safe(item) async for item in cursor]
    return {"total": total, "page": page, "page_size": page_size, "uploads": uploads}


@router.delete("/internal/uploads/{upload_id}")
async def internal_delete_upload(
    upload_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    upload = await db["resume_uploads"].find_one(
        {"upload_id": upload_id},
        {"_id": 0, "trainer_id": 1, "original_file_s3_bucket": 1, "original_file_s3_key": 1},
    )
    if not upload:
        raise HTTPException(404, "Resume upload not found")
    if upload.get("original_file_s3_key"):
        try:
            await asyncio.to_thread(
                delete_object,
                upload.get("original_file_s3_bucket") or settings.RESUME_S3_BUCKET,
                upload["original_file_s3_key"],
                settings.S3_REGION,
            )
        except Exception as exc:
            logger.exception("Could not delete resume object %s", upload_id)
            raise HTTPException(503, "Resume storage is unavailable") from exc
    await db["resume_uploads"].delete_one({"upload_id": upload_id})
    return {"success": True, "deleted": upload_id, "trainer_id": upload.get("trainer_id")}


@router.delete("/internal/domain/{domain}")
async def internal_delete_domain_uploads(
    domain: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    import re
    pattern = re.escape(domain.strip())
    query = {"$or": [
        {f"extracted_data.{field}": {"$regex": pattern, "$options": "i"}}
        for field in ("technology_category", "primary_category", "category", "domain", "secondary_categories", "skills", "technologies")
    ]}
    records = await db["resume_uploads"].find(
        query, {"_id": 0, "upload_id": 1, "original_file_s3_bucket": 1, "original_file_s3_key": 1}
    ).to_list(10000)
    for upload in records:
        key = upload.get("original_file_s3_key")
        if not key:
            continue
        try:
            await asyncio.to_thread(
                delete_object,
                upload.get("original_file_s3_bucket") or settings.RESUME_S3_BUCKET,
                key,
                settings.S3_REGION,
            )
        except Exception as exc:
            logger.exception("Could not delete resume object %s", upload.get("upload_id"))
            raise HTTPException(503, "Resume storage is unavailable; no upload records were deleted") from exc
    if records:
        await db["resume_uploads"].delete_many({"upload_id": {"$in": [item["upload_id"] for item in records]}})
    return {"success": True, "deleted_count": len(records)}


@router.patch("/internal/uploads/{upload_id}")
async def internal_update_upload_metadata(
    upload_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    allowed = {
        key: str(payload[key]).strip()[:500]
        for key in (
            "source_category", "owner_user_id", "trainer_account_email", "trainer_profile_name", "trainer_id"
        )
        if key in payload and payload[key] is not None
    }
    if not allowed:
        raise HTTPException(422, "No supported resume metadata fields were supplied")
    allowed["updated_at"] = datetime.utcnow()
    result = await db["resume_uploads"].update_one({"upload_id": upload_id}, {"$set": allowed})
    if not result.matched_count:
        raise HTTPException(404, "Resume upload not found")
    return {"success": True, "upload_id": upload_id, **allowed}


@router.get("/internal/agent-candidates")
async def internal_agent_resume_candidates(
    limit: int = Query(default=25, ge=1, le=100),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    rows = await db["resume_uploads"].find(
        {"processing_status": {"$nin": ["auto_profiled", "confirmed", "deleted"]},
         "source_category": {"$ne": "trainer_registration"}},
        {"_id": 0, "upload_id": 1, "trainer_id": 1, "processing_status": 1,
         "extracted_data": 1, "source_category": 1, "created_at": 1},
    ).sort("created_at", -1).limit(limit).to_list(length=limit)
    return {"uploads": rows}


@router.get("/internal/uploads/{upload_id}/agent-record")
async def internal_agent_resume_record(
    upload_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    upload = await db["resume_uploads"].find_one(
        {"upload_id": upload_id},
        {"_id": 0, "upload_id": 1, "trainer_id": 1, "source_category": 1,
         "processing_status": 1, "extracted_data": 1, "trainer_account_email": 1,
         "trainer_profile_name": 1, "owner_user_id": 1},
    )
    if not upload:
        raise HTTPException(404, "Resume upload not found")
    return {"upload": upload}


@router.patch("/internal/uploads/{upload_id}/agent-state")
async def internal_update_agent_resume_state(
    upload_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    fields = payload.get("set")
    allowed = {"processing_status", "needs_review", "trainer_id", "auto_profiled_at"}
    if not isinstance(fields, dict) or not fields or set(fields) - allowed:
        raise HTTPException(422, "Resume agent update contains unsupported fields")
    fields = {**fields, "updated_at": datetime.utcnow()}
    result = await db["resume_uploads"].update_one({"upload_id": upload_id}, {"$set": fields})
    if not result.matched_count:
        raise HTTPException(404, "Resume upload not found")
    return {"updated": True}


@router.get("/internal/uploads/{upload_id}/file")
async def internal_download_upload_file(
    upload_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    upload = await db["resume_uploads"].find_one(
        {"upload_id": upload_id},
        {"_id": 0, "filename": 1, "content_type": 1, "original_file": 1,
         "original_file_s3_bucket": 1, "original_file_s3_key": 1},
    )
    if not upload:
        raise HTTPException(404, "Resume upload not found")
    try:
        content = (
            await asyncio.to_thread(
                download_bytes,
                upload.get("original_file_s3_bucket") or settings.RESUME_S3_BUCKET,
                upload["original_file_s3_key"],
                settings.S3_REGION,
            )
            if upload.get("original_file_s3_key")
            else bytes(upload.get("original_file") or b"")
        )
    except Exception as exc:
        logger.exception("Could not download resume upload %s", upload_id)
        raise HTTPException(503, "Resume storage is unavailable") from exc
    filename = str(upload.get("filename") or "trainer-resume").replace('"', "")[:240]
    return Response(
        content=content,
        media_type=upload.get("content_type") or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class ConfirmResumeRequest(BaseModel):
    upload_id: str
    corrections: Optional[Dict[str, Any]] = None


class BulkConfirmRequest(BaseModel):
    upload_ids: List[str] = []
    corrections: Optional[Dict[str, Dict[str, Any]]] = None


PROFILE_FIELDS = {
    "name", "email", "phone", "location", "linkedin", "role_designation",
    "experience_years", "experience_raw", "skills", "technologies",
    "technology_category", "primary_category", "secondary_categories", "category", "domain", "summary",
    "education", "domain_experience", "experience_by_domain",
    "certifications", "training_count", "past_clients", "day_rate", "hourly_rate",
    "profile_score", "resume_rank_score", "trainer_rating", "score_breakdown",
}


async def _trainer_request(method: str, path: str, **kwargs) -> Dict[str, Any]:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Trainer service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.request(
                method,
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}{path}",
                headers={"X-Internal-Service-Token": token},
                **kwargs,
            )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        if 400 <= exc.response.status_code < 500:
            raise HTTPException(exc.response.status_code, "Trainer service rejected resume confirmation") from exc
        raise HTTPException(503, "Trainer service could not apply resume confirmation") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Trainer service is unavailable") from exc


async def _confirm_extracted_profile(upload: Dict[str, Any], corrections: Optional[Dict[str, Any]] = None):
    """Ask trainer-service to apply reviewed evidence to its owned trainer records."""
    trainer_id = upload.get("trainer_id")
    if not trainer_id:
        raise HTTPException(422, "Resume upload has no trainer identity")
    profile = dict(upload.get("extracted_data") or {})
    result = await _trainer_request(
        "POST",
        "/api/v1/trainers/internal/resume-profile/confirm",
        json={
            "trainer_id": trainer_id,
            "profile": {key: value for key, value in profile.items() if key in PROFILE_FIELDS},
            "corrections": corrections or {},
            "extracted_text": upload.get("extracted_text") or "",
        },
    )
    resolved_trainer_id = str(result.get("trainer_id") or trainer_id)
    return str(result.get("action") or "updated"), resolved_trainer_id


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


@router.get("")
async def list_resume_uploads(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = None,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    # Trainer self-service resumes have their own directory and review workflow.
    query: Dict[str, Any] = {"source_category": {"$ne": "trainer_registration"}}
    if status:
        query["processing_status"] = status
    total = await db["resume_uploads"].count_documents(query)
    skip = (page - 1) * page_size
    cursor = (
        db["resume_uploads"]
        .find(query, {"_id": 0, "extracted_text": 0, "original_file": 0,
                      "original_file_s3_bucket": 0, "original_file_s3_key": 0})
        .sort("created_at", -1)
        .skip(skip)
        .limit(page_size)
    )
    items = [_json_safe(d) async for d in cursor]
    return {
        "success": True,
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": max(1, (total + page_size - 1) // page_size),
        "uploads": items,
    }


@router.get("/by-upload/{upload_id}")
async def get_trainer_by_upload(upload_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    upload = await db["resume_uploads"].find_one(
        {"upload_id": upload_id, "source_category": {"$ne": "trainer_registration"}},
        {"_id": 0, "extracted_text": 0, "original_file": 0,
         "original_file_s3_bucket": 0, "original_file_s3_key": 0},
    )
    if not upload:
        raise HTTPException(404, "Upload not found")
    trainer_id = upload.get("trainer_id")
    trainer = {}
    if trainer_id:
        result = await _trainer_request("GET", f"/api/v1/trainers/internal/by-id/{trainer_id}")
        trainer = result.get("trainer") or {}
        trainer.pop("resume", None)
    return {"success": True, "upload": _json_safe(upload), "trainer": _json_safe(trainer)}


@router.get("/{upload_id}")
async def get_resume_upload(upload_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    doc = await db["resume_uploads"].find_one(
        {"upload_id": upload_id, "source_category": {"$ne": "trainer_registration"}},
        {"_id": 0, "extracted_text": 0, "original_file": 0,
         "original_file_s3_bucket": 0, "original_file_s3_key": 0},
    )
    if not doc:
        raise HTTPException(404, "Upload not found")
    return {"success": True, "upload": _json_safe(doc)}


@router.get("/resume-status/{upload_id}")
async def get_resume_status(upload_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    doc = await db["resume_uploads"].find_one(
        {"upload_id": upload_id},
        {"_id": 0, "upload_id": 1, "processing_status": 1, "trainer_id": 1, "filename": 1, "created_at": 1},
    )
    if not doc:
        raise HTTPException(404, "Upload not found")
    return {"success": True, **_json_safe(doc)}


@router.post("/confirm-resume/{upload_id}")
async def confirm_resume(
    upload_id: str,
    payload: ConfirmResumeRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Apply manual corrections to a parsed resume and mark it confirmed."""
    upload = await db["resume_uploads"].find_one({"upload_id": upload_id}, {"_id": 0})
    if not upload:
        raise HTTPException(404, "Upload not found")
    if upload.get("source_category") == "trainer_registration":
        raise HTTPException(409, "Trainer registration resumes are reviewed from Trainer Applications")

    trainer_id = upload.get("trainer_id")
    now = datetime.utcnow()
    corrections = payload.corrections or {}

    action = "already_confirmed"
    trainer_response = await _trainer_request(
        "GET", f"/api/v1/trainers/internal/by-id/{trainer_id}"
    ) if trainer_id else {"trainer": {}}
    trainer_state = trainer_response.get("trainer") or {}
    if upload.get("processing_status") != "confirmed" or not trainer_state or trainer_state.get("needs_review"):
        action, trainer_id = await _confirm_extracted_profile(
            upload, corrections or upload.get("corrections_applied") or {},
        )
        if trainer_id != upload.get("trainer_id"):
            await db["resume_uploads"].update_one(
                {"upload_id": upload_id},
                {"$set": {"trainer_id": trainer_id, "matched_existing_trainer": True}},
            )

    update_fields: Dict[str, Any] = {"processing_status": "confirmed", "confirmed_at": now, "updated_at": now}
    if corrections:
        update_fields["corrections_applied"] = corrections

    await db["resume_uploads"].update_one({"upload_id": upload_id}, {"$set": update_fields})

    return {"success": True, "upload_id": upload_id, "trainer_id": trainer_id, "status": "confirmed", "action": action}


@router.post("/confirm-resumes")
async def confirm_resumes_bulk(
    payload: BulkConfirmRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Bulk-confirm multiple resume uploads."""
    confirmed = 0
    for uid in payload.upload_ids:
        corrections = (payload.corrections or {}).get(uid, {})
        req = ConfirmResumeRequest(upload_id=uid, corrections=corrections or None)
        try:
            await confirm_resume(uid, req, db)
            confirmed += 1
        except HTTPException:
            pass
    return {"success": True, "confirmed": confirmed, "total": len(payload.upload_ids)}


@router.delete("/{upload_id}")
async def delete_resume_upload(upload_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    doc = await db["resume_uploads"].find_one(
        {"upload_id": upload_id},
        {"_id": 0, "trainer_id": 1, "original_file_s3_bucket": 1, "original_file_s3_key": 1},
    )
    if not doc:
        raise HTTPException(404, "Upload not found")
    if doc.get("original_file_s3_key"):
        settings = get_settings()
        try:
            await asyncio.to_thread(
                delete_object,
                doc.get("original_file_s3_bucket") or settings.RESUME_S3_BUCKET,
                doc["original_file_s3_key"],
                settings.S3_REGION,
            )
        except Exception as exc:
            logger.exception("Could not delete resume object %s from S3", upload_id)
            raise HTTPException(503, "Resume storage is unavailable") from exc
    await db["resume_uploads"].delete_one({"upload_id": upload_id})
    return {"success": True, "deleted": upload_id, "trainer_id": doc.get("trainer_id")}
