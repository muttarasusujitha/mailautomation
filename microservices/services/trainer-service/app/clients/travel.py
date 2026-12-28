"""Private client for travel-service owned booking tasks."""
import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from app.config import get_settings


def _headers() -> dict[str, str]:
    token = get_settings().INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(503, "Travel service access is not configured")
    return {"X-Internal-Service-Token": token}


async def _request(method: str, path: str, *, params: dict | None = None, json: dict | None = None) -> dict:
    url = f"{get_settings().TRAVEL_SERVICE_URL.rstrip('/')}/api/v1/travel/internal{path}"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(
                method, url, headers=_headers(), params=params,
                json=jsonable_encoder(json) if json is not None else None,
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Travel service returned an invalid response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {}
        if exc.response.status_code in {409, 422}:
            raise HTTPException(exc.response.status_code, "Travel service rejected the booking operation") from exc
        raise HTTPException(503, "Travel service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Travel service is unavailable") from exc


async def list_booking_tasks(*, statuses: list[str] | None = None, limit: int = 200) -> list[dict]:
    result = await _request("GET", "/booking-tasks", params={"status": ",".join(statuses or []), "limit": limit})
    return [row for row in result.get("tasks", []) if isinstance(row, dict)]


async def get_booking_task(booking_task_id: str) -> dict:
    result = await _request("GET", f"/booking-tasks/{booking_task_id}")
    return result.get("task") or {}


async def create_booking_task(fields: dict) -> tuple[dict, bool]:
    result = await _request("POST", "/booking-tasks", json={"fields": fields})
    return result.get("task") or {}, bool(result.get("created"))


async def update_booking_task(booking_task_id: str, fields: dict) -> None:
    await _request("PATCH", f"/booking-tasks/{booking_task_id}", json={"fields": fields})


async def claim_booking_task(booking_task_id: str, *, category: str, offer_id: str) -> None:
    result = await _request("POST", f"/booking-tasks/{booking_task_id}/claim", json={"category": category, "offer_id": offer_id})
    if not result.get("claimed"):
        raise HTTPException(409, "Travel booking task could not be claimed")
