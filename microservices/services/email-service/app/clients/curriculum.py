"""Authenticated client for the curriculum/ToC service."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def get_toc_by_requirement(requirement_id: str) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Curriculum service access is not configured")
    url = (
        f"{settings.CURRICULUM_SERVICE_URL.rstrip('/')}/api/v1/toc/"
        f"internal/by-requirement/{requirement_id}"
    )
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Curriculum service returned an invalid response")
        return result.get("toc") or {}
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Curriculum service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Curriculum service is unavailable") from exc
