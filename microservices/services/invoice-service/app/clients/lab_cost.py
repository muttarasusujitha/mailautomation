"""Authenticated reads from the lab-cost service."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def get_lab_cost_request(requirement_id: str) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Lab-cost service access is not configured")
    url = (
        f"{settings.LAB_COST_SERVICE_URL.rstrip('/')}/api/v1/toc/lab-cost/"
        f"internal/requests/by-requirement/{requirement_id}"
    )
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Lab-cost service returned an invalid response")
        return result.get("request") or {}
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {}
        raise HTTPException(503, "Lab-cost service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Lab-cost service is unavailable") from exc
