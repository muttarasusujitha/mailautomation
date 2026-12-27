"""Authenticated reads of global admin configuration from auth-service."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def get_admin_settings() -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Auth service settings access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                f"{settings.AUTH_SERVICE_URL.rstrip('/')}/api/v1/internal/admin-settings",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        response.raise_for_status()
        result = response.json()
        doc = result.get("settings") if isinstance(result, dict) else None
        return doc if isinstance(doc, dict) else {}
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Auth service could not load global settings") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Auth service is unavailable") from exc


async def update_scheduler_settings(fields: dict) -> None:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Auth service settings access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.patch(
                f"{settings.AUTH_SERVICE_URL.rstrip('/')}/api/v1/internal/admin-settings/scheduler",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN}, json=fields,
            )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Auth service rejected the scheduler settings update") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Auth service is unavailable") from exc
