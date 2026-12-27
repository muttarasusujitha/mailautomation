"""Owner-service reads used to assemble the client pipeline view."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def _request(url: str, *, method: str = "GET", params: dict | None = None, json: dict | None = None) -> dict:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(503, "Pipeline service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.request(
                method, url, params=params, json=json,
                headers={"X-Internal-Service-Token": token},
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Pipeline owner returned an invalid response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {}
        raise HTTPException(503, "Pipeline owner rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Pipeline owner is unavailable") from exc


async def list_pipeline_requirements(*, status: str | None, pipeline: str | None, skip: int, limit: int) -> dict:
    settings = get_settings()
    params = {"skip": skip, "limit": limit}
    if status:
        params["status"] = status
    if pipeline:
        params["pipeline"] = pipeline
    return await _request(
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/pipeline",
        params=params,
    )


async def get_pipeline_shortlists(requirement_ids: list[str]) -> dict[str, dict]:
    settings = get_settings()
    result = await _request(
        f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/by-requirements",
        json={"requirement_ids": requirement_ids},
    )
    return result.get("shortlists") or {}


async def get_pipeline_trainers(trainer_ids: list[str]) -> dict[str, dict]:
    settings = get_settings()
    result = await _request(
        f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/trainers/internal/by-ids",
        json={"trainer_ids": trainer_ids},
    )
    return result.get("trainers") or {}


async def get_requirement_email_timelines(requirement_ids: list[str], *, per_requirement_limit: int = 200) -> dict[str, list[dict]]:
    settings = get_settings()
    timelines: dict[str, list[dict]] = {}
    url = f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/requirement-timelines"
    for start in range(0, len(requirement_ids), 100):
        result = await _request(
            url, method="POST", params={"per_requirement_limit": per_requirement_limit},
            json={"requirement_ids": requirement_ids[start:start + 100]},
        )
        timelines.update(result.get("timelines") or {})
    return timelines
