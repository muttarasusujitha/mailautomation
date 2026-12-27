"""Authenticated client for requirement-owned delivery status."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def get_requirement(requirement_id: str) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Requirements service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-id/{requirement_id}",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Requirements service returned an invalid response")
        return result.get("requirement") or {}
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {}
        raise HTTPException(503, "Requirements service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Requirements service is unavailable") from exc


async def update_whatsapp_group(
    requirement_id: str,
    *,
    scope: str,
    status: str,
    group_id: str | None = None,
    invite_link: str | None = None,
) -> None:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Requirements service access is not configured")
    payload = {"scope": scope, "status": status}
    if group_id is not None:
        payload["group_id"] = group_id
    if invite_link is not None:
        payload["invite_link"] = invite_link
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.patch(
                f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-id/"
                f"{requirement_id}/whatsapp-group",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json=payload,
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or result.get("updated") is not True:
            raise HTTPException(502, "Requirements service did not confirm the WhatsApp update")
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(404, "Requirement not found") from exc
        raise HTTPException(503, "Requirements service rejected the WhatsApp update") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Requirements service is unavailable") from exc
