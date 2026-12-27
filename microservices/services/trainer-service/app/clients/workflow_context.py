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


async def _request(method: str, url: str, *, json: dict | None = None, params: dict | None = None) -> dict:
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(
                method, url, headers=_headers(),
                json=jsonable_encoder(json) if json is not None else None,
                params=params,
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


async def find_requirement_by_client_email(email: str) -> dict:
    settings = get_settings()
    result = await _request(
        "GET",
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-client-email",
        params={"email": email},
    )
    return result.get("requirement") or {}


async def get_selected_requirement_rows(exclude_requirement_id: str = "", trainer_id: str = "") -> list[dict]:
    settings = get_settings()
    result = await _request(
        "GET",
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/selected-trainer-ids",
        params={"exclude_requirement_id": exclude_requirement_id, "trainer_id": trainer_id},
    )
    rows = result.get("requirements") or []
    return [row for row in rows if isinstance(row, dict)]


async def get_requirements_by_ids(requirement_ids: list[str]) -> dict[str, dict]:
    settings = get_settings()
    ids = list(dict.fromkeys(value.strip() for value in requirement_ids if isinstance(value, str) and value.strip()))
    documents: dict[str, dict] = {}
    for start in range(0, len(ids), 200):
        result = await _request(
            "POST",
            f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-ids",
            json={"requirement_ids": ids[start:start + 200]},
        )
        batch = result.get("requirements") or {}
        if isinstance(batch, dict):
            documents.update({str(key): value for key, value in batch.items() if isinstance(value, dict)})
    return documents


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


async def get_learning_requirement_options(limit: int = 500) -> list[dict]:
    settings = get_settings()
    result = await _request(
        "GET",
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/learning-portal/options",
        params={"limit": max(1, min(int(limit), 500))},
    )
    return [row for row in result.get("items", []) if isinstance(row, dict)]


async def get_learning_requirement_option(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _request(
        "GET",
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/learning-portal/options/{requirement_id}",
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


async def get_curriculum_domain_terms(limit: int = 1000) -> list[dict]:
    settings = get_settings()
    result = await _request(
        "GET",
        f"{settings.CURRICULUM_SERVICE_URL.rstrip('/')}/api/v1/toc/internal/domain-terms",
        params={"limit": max(1, min(int(limit), 1000))},
    )
    return [item for item in result.get("items", []) if isinstance(item, dict)]
