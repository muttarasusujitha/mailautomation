"""Authenticated owner-service reads used by curriculum workflows."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def get_requirement(requirement_id: str) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Client requirements service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-id/{requirement_id}",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        result = response.json()
        return result.get("requirement") or {} if isinstance(result, dict) else {}
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Client requirements service is unavailable") from exc


async def get_generation_mode() -> str:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Client requirements service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/generation-mode",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        response.raise_for_status()
        result = response.json()
        mode = str(result.get("generation_mode") or "template").strip().lower() if isinstance(result, dict) else "template"
        return mode if mode in {"ai", "template"} else "template"
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Client requirements service is unavailable") from exc
