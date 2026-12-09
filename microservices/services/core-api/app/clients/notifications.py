"""HTTP client for notification-service contracts used by core-api."""
from datetime import datetime
from typing import Any, Dict, Optional

import httpx
from fastapi import HTTPException

from app.config import get_settings

settings = get_settings()


def _headers() -> dict:
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(status_code=503, detail="Notification service contract is not configured")
    return {"X-Internal-Service-Token": token}


async def list_logs(channel: str, page: int, page_size: int, status: Optional[str]) -> Dict[str, Any]:
    params: dict = {"page": page, "page_size": page_size}
    if status:
        params["status"] = status
    url = f"{settings.NOTIFICATION_SERVICE_URL.rstrip('/')}/api/v1/internal/notifications/logs/{channel}"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(url, params=params, headers=_headers())
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"Notification service unavailable: {exc}") from exc


async def whatsapp_metrics(start_at: Optional[datetime] = None, end_at: Optional[datetime] = None) -> Dict[str, int]:
    params: dict = {}
    if start_at is not None and end_at is not None:
        params = {"start_at": start_at.isoformat(), "end_at": end_at.isoformat()}
    url = f"{settings.NOTIFICATION_SERVICE_URL.rstrip('/')}/api/v1/internal/notifications/whatsapp/metrics"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(url, params=params, headers=_headers())
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"Notification service unavailable: {exc}") from exc


async def clear_logs(channel: str) -> int:
    url = f"{settings.NOTIFICATION_SERVICE_URL.rstrip('/')}/api/v1/internal/notifications/logs/{channel}"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.delete(url, headers=_headers())
            response.raise_for_status()
            return int(response.json().get("deleted_count", 0))
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"Notification service unavailable: {exc}") from exc
