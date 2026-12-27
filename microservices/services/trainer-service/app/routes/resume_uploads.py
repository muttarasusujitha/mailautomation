"""Compatibility facade for resume uploads owned by resume-evidence-service."""

from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from app.clients.resume_evidence import request_resume_evidence

router = APIRouter()

PROFILE_FIELDS = {
    "name", "email", "phone", "location", "linkedin", "role_designation",
    "experience_years", "experience_raw", "skills", "technologies",
    "technology_category", "primary_category", "secondary_categories", "category", "domain", "summary",
    "education", "domain_experience", "experience_by_domain", "certifications",
    "training_count", "past_clients", "day_rate", "hourly_rate", "profile_score",
    "resume_rank_score", "trainer_rating", "score_breakdown",
}


class ConfirmResumeRequest(BaseModel):
    upload_id: str
    corrections: Optional[Dict[str, Any]] = None


class BulkConfirmRequest(BaseModel):
    upload_ids: List[str] = []
    corrections: Optional[Dict[str, Dict[str, Any]]] = None


@router.get("")
async def list_resume_uploads(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: Optional[str] = None,
):
    return await request_resume_evidence(
        "GET", "/api/v1/resume-uploads/internal/uploads",
        params={"page": page, "page_size": page_size, "status": status,
                "exclude_trainer_registration": True},
    )


@router.get("/by-upload/{upload_id}")
async def get_trainer_by_upload(upload_id: str):
    response = await request_resume_evidence(
        "GET", f"/api/v1/resume-uploads/internal/uploads/{quote(upload_id, safe='')}"
    )
    return {"success": True, "upload": response.get("upload") or {}, "trainer": {}}


@router.get("/resume-status/{upload_id}")
async def get_resume_status(upload_id: str):
    response = await request_resume_evidence(
        "GET", f"/api/v1/resume-uploads/internal/uploads/{quote(upload_id, safe='')}"
    )
    upload = response.get("upload") or {}
    return {"success": True, **{
        key: upload.get(key)
        for key in ("upload_id", "processing_status", "trainer_id", "filename", "created_at")
    }}


@router.get("/{upload_id}")
async def get_resume_upload(upload_id: str):
    response = await request_resume_evidence(
        "GET", f"/api/v1/resume-uploads/internal/uploads/{quote(upload_id, safe='')}"
    )
    return {"success": True, "upload": response.get("upload") or {}}


@router.post("/confirm-resume/{upload_id}")
async def confirm_resume(upload_id: str, payload: ConfirmResumeRequest):
    return await request_resume_evidence(
        "POST", f"/api/v1/resume-uploads/confirm-resume/{quote(upload_id, safe='')}",
        json={"upload_id": upload_id, "corrections": payload.corrections or {}},
    )


@router.post("/confirm-resumes")
async def confirm_resumes_bulk(payload: BulkConfirmRequest):
    confirmed = 0
    for upload_id in payload.upload_ids:
        try:
            await confirm_resume(
                upload_id,
                ConfirmResumeRequest(upload_id=upload_id, corrections=(payload.corrections or {}).get(upload_id)),
            )
            confirmed += 1
        except HTTPException:
            continue
    return {"success": True, "confirmed": confirmed, "total": len(payload.upload_ids)}


@router.delete("/{upload_id}")
async def delete_resume_upload(upload_id: str):
    return await request_resume_evidence(
        "DELETE", f"/api/v1/resume-uploads/internal/uploads/{quote(upload_id, safe='')}"
    )
