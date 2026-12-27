"""Authenticated read contracts for domains referenced by LMS courses."""

import httpx
from fastapi import HTTPException
from urllib.parse import quote

from app.config import get_settings


def _headers() -> dict[str, str]:
    token = get_settings().INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(503, "Internal domain-service access is not configured")
    return {"X-Internal-Service-Token": token}


async def list_course_requirements(limit: int = 500) -> list[dict]:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/learning-portal/options",
                params={"limit": limit},
                headers=_headers(),
            )
        response.raise_for_status()
        return response.json().get("items", [])
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Client requirements service could not list course options") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Client requirements service is unavailable") from exc


async def get_requirement(requirement_id: str) -> dict | None:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/learning-portal/options/{quote(requirement_id, safe='')}",
                headers=_headers(),
            )
        response.raise_for_status()
        return response.json().get("requirement") or None
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Client requirements service could not load the requirement") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Client requirements service is unavailable") from exc


async def profiles_by_owner_ids(owner_ids: list[str]) -> dict[str, dict]:
    if not owner_ids:
        return {}
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/trainers/internal/profiles/by-owner-ids",
                json={"owner_user_ids": owner_ids[:500]},
                headers=_headers(),
            )
        response.raise_for_status()
        return response.json().get("profiles", {})
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Trainer service could not load course-owner profiles") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Trainer service is unavailable") from exc
