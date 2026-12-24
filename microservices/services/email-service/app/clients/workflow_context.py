"""Authenticated read contracts for recipient-safety decisions."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def _get(url: str) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Workflow context access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Workflow service returned an invalid response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Workflow service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Workflow service is unavailable") from exc


async def get_requirement(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.CORE_API_URL.rstrip('/')}/api/v1/requirements/internal/by-id/{requirement_id}"
    )
    return result.get("requirement") or {}


async def get_shortlist(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/by-requirement/{requirement_id}"
    )
    return result.get("shortlist") or {}


async def get_trainer(trainer_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/trainers/internal/by-id/{trainer_id}"
    )
    return result.get("trainer") or {}
