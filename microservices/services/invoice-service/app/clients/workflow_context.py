"""Authenticated reads and finance-status updates for owning domain APIs."""
import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from app.config import get_settings


def _headers() -> dict[str, str]:
    token = get_settings().INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(503, "Workflow service access is not configured")
    return {"X-Internal-Service-Token": token}


async def _request(method: str, url: str, *, json: dict | None = None) -> dict:
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(
                method, url, headers=_headers(),
                json=jsonable_encoder(json) if json is not None else None,
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Workflow service returned an invalid response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {}
        raise HTTPException(503, "Workflow service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Workflow service is unavailable") from exc


async def get_requirement(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _request(
        "GET",
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-id/{requirement_id}",
    )
    return result.get("requirement") or {}


async def get_generation_mode() -> str:
    settings = get_settings()
    result = await _request(
        "GET",
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/generation-mode",
    )
    mode = str(result.get("generation_mode") or "template").strip().lower()
    return mode if mode in {"ai", "template"} else "template"


async def update_requirement_finance_status(requirement_id: str, updates: dict) -> None:
    settings = get_settings()
    result = await _request(
        "PATCH",
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-id/{requirement_id}/finance-status",
        json=updates,
    )
    if not result.get("updated"):
        raise HTTPException(404, "Requirement finance status was not updated")


async def get_trainer(trainer_id: str) -> dict:
    settings = get_settings()
    result = await _request(
        "GET",
        f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/trainers/internal/by-id/{trainer_id}",
    )
    return result.get("trainer") or {}
