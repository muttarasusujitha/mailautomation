"""Authenticated reads from the requirement, email and curriculum owners."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def _get(url: str, *, params: dict | None = None) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Owner service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.get(
                url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                params=params,
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Owner service returned an invalid response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {}
        raise HTTPException(503, "Owner service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Owner service is unavailable") from exc


async def get_requirements_by_ids(requirement_ids: list[str]) -> dict[str, dict]:
    settings = get_settings()
    if not requirement_ids:
        return {}
    if len(requirement_ids) > 200:
        raise HTTPException(422, "At most 200 requirement IDs can be requested")
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Client requirements service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.post(
                f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-ids",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json={"requirement_ids": requirement_ids},
            )
        response.raise_for_status()
        result = response.json()
        return result.get("requirements") or {} if isinstance(result, dict) else {}
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Client requirements service is unavailable") from exc


async def get_source_email(email_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/emails/internal/source-context/{email_id}"
    )
    return result.get("email") or {}


async def get_client_lab_cost_deliveries(limit: int = 200) -> list[dict]:
    settings = get_settings()
    result = await _get(
        f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/emails/internal/lab-cost/client-deliveries",
        params={"limit": limit},
    )
    return result.get("items") or []


async def get_saved_lab_agenda(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.CURRICULUM_SERVICE_URL.rstrip('/')}/api/v1/toc/internal/lab-agenda/{requirement_id}"
    )
    return result.get("agenda") or {}


async def get_toc_by_id(toc_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.CURRICULUM_SERVICE_URL.rstrip('/')}/api/v1/toc/internal/by-id/{toc_id}"
    )
    return result.get("toc") or {}


async def get_sent_lab_cost_delivery(email_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/emails/internal/lab-cost/client-deliveries/{email_id}"
    )
    return result.get("item") or {}


async def get_generation_mode() -> str:
    settings = get_settings()
    result = await _get(
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/generation-mode"
    )
    mode = str(result.get("generation_mode") or "template").strip().lower()
    return mode if mode in {"ai", "template"} else "template"
