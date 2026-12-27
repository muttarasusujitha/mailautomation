"""Compatibility calls for resume evidence owned by resume-evidence-service."""

import httpx
from urllib.parse import quote
from fastapi import HTTPException

from app.config import get_settings


async def request_resume_evidence(method: str, path: str, **kwargs) -> dict:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Resume evidence service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.request(
                method,
                f"{settings.RESUME_EVIDENCE_SERVICE_URL.rstrip('/')}{path}",
                headers={"X-Internal-Service-Token": token},
                **kwargs,
            )
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(404, "Resume upload not found") from exc
        if 400 <= exc.response.status_code < 500:
            raise HTTPException(exc.response.status_code, "Resume evidence service rejected the request") from exc
        raise HTTPException(503, "Resume evidence service could not complete the request") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Resume evidence service is unavailable") from exc


async def download_resume_file(upload_id: str) -> tuple[bytes, str, str]:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Resume evidence service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.get(
                f"{settings.RESUME_EVIDENCE_SERVICE_URL.rstrip('/')}/api/v1/resume-uploads/internal/uploads/{quote(upload_id, safe='')}/file",
                headers={"X-Internal-Service-Token": token},
            )
        response.raise_for_status()
        return (
            response.content,
            response.headers.get("content-type", "application/octet-stream"),
            response.headers.get("content-disposition", 'attachment; filename="trainer-resume"'),
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(404, "Resume file not found") from exc
        raise HTTPException(503, "Resume evidence service could not download the file") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Resume evidence service is unavailable") from exc
