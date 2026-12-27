"""Private client for notification-service owned offline coordination tasks."""
import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from app.config import get_settings


def _headers() -> dict[str, str]:
    token = get_settings().INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(503, "Notification service access is not configured")
    return {"X-Internal-Service-Token": token}


async def _request(method: str, *, requirement_id: str, trainer_id: str, fields: dict | None = None, booking_requested_item: str | None = None) -> dict:
    settings = get_settings()
    url = f"{settings.NOTIFICATION_SERVICE_URL.rstrip('/')}/api/v1/internal/offline-coordination/tasks"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(
                method, url, headers=_headers(),
                params={"requirement_id": requirement_id, "trainer_id": trainer_id},
                json=jsonable_encoder({
                    "fields": fields or {},
                    "booking_requested_item": booking_requested_item,
                }) if method == "PATCH" else None,
            )
        response.raise_for_status()
        result = response.json()
        return result.get("task") if isinstance(result, dict) and isinstance(result.get("task"), dict) else {}
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {}
        raise HTTPException(503, "Notification service rejected the offline coordination request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Notification service is unavailable") from exc


async def get_offline_coordination_task(requirement_id: str, trainer_id: str) -> dict:
    return await _request("GET", requirement_id=requirement_id, trainer_id=trainer_id)


async def update_offline_coordination_task(requirement_id: str, trainer_id: str, fields: dict) -> dict:
    return await _request("PATCH", requirement_id=requirement_id, trainer_id=trainer_id, fields=fields)


async def add_offline_booking_requested_item(requirement_id: str, trainer_id: str, category: str) -> dict:
    return await _request("PATCH", requirement_id=requirement_id, trainer_id=trainer_id, booking_requested_item=category)
