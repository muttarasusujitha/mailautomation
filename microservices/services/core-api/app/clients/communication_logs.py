import httpx
from fastapi import HTTPException

from app.config import get_settings


async def _get(url: str, *, params: dict | None = None) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Communication log access is not configured")
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.get(
                url,
                params=params,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
            if response.status_code == 404:
                raise HTTPException(404, "Email log not found")
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, dict):
            raise HTTPException(502, "Communication service returned an invalid response")
        return payload
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Communication service is unavailable") from exc


async def email_logs(*, page: int, page_size: int, customer_id: str | None, direction: str | None, status: str | None) -> dict:
    settings = get_settings()
    return await _get(
        f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/emails/internal/logs",
        params={"page": page, "page_size": page_size, "customer_id": customer_id, "direction": direction, "status": status},
    )


async def email_log(log_id: str) -> dict:
    settings = get_settings()
    return await _get(f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/emails/internal/logs/{log_id}")


async def delivery_logs(channel: str, *, page: int, page_size: int, status: str | None) -> dict:
    settings = get_settings()
    return await _get(
        f"{settings.NOTIFICATION_SERVICE_URL.rstrip('/')}/api/v1/internal/notifications/logs/{channel}",
        params={"page": page, "page_size": page_size, "status": status},
    )
