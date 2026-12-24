"""Authenticated clients for the lab-cost request lifecycle."""
import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from app.config import get_settings


async def _request(method: str, path: str, *, params: dict | None = None, json: dict | None = None) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Lab-cost service access is not configured")
    url = f"{settings.LAB_COST_SERVICE_URL.rstrip('/')}/api/v1/toc/lab-cost/internal/requests/{path.lstrip('/')}"
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.request(
                method, url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                params=params,
                json=jsonable_encoder(json) if json is not None else None,
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Lab-cost service returned an invalid response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {}
        raise HTTPException(503, "Lab-cost service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Lab-cost service is unavailable") from exc


async def get_by_source(source_email_id: str) -> dict:
    result = await _request("GET", f"by-source/{source_email_id}")
    return result.get("request") or {}


async def get_by_thread(client_email: str, gmail_thread_id: str = "") -> dict:
    result = await _request(
        "GET", "by-thread", params={"client_email": client_email, "gmail_thread_id": gmail_thread_id},
    )
    return result.get("request") or {}


async def get_by_requirement(requirement_id: str) -> dict:
    result = await _request("GET", f"by-requirement/{requirement_id}")
    return result.get("request") or {}


async def upsert_by_source(source_email_id: str, document: dict) -> dict:
    result = await _request("PUT", f"by-source/{source_email_id}", json=document)
    request = result.get("request") or {}
    if not request:
        raise HTTPException(502, "Lab-cost service did not persist the request")
    return request


async def update_by_source(source_email_id: str, updates: dict, unset: list[str] | None = None) -> dict:
    result = await _request(
        "PATCH", f"by-source/{source_email_id}", json={"set": updates, "unset": unset or []},
    )
    request = result.get("request") or {}
    if not request:
        raise HTTPException(404, "Lab-cost request not found")
    return request


async def update_by_requirement(
    requirement_id: str,
    updates: dict,
    *,
    unset: list[str] | None = None,
    expected_status: str | None = None,
    expected_pending_attachments: list | None = None,
) -> bool:
    payload: dict = {"set": updates, "unset": unset or []}
    if expected_status is not None:
        payload["expected_status"] = expected_status
    if expected_pending_attachments is not None:
        payload["expected_pending_attachments"] = expected_pending_attachments
    result = await _request("PATCH", f"by-requirement/{requirement_id}", json=payload)
    return bool(result.get("updated"))
