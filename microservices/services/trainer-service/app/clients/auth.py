"""Internal client for account data owned by auth-service."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def get_user(user_id: str) -> dict | None:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Internal auth-service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                f"{settings.AUTH_SERVICE_URL.rstrip('/')}/api/v1/internal/users/{user_id}",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Auth service could not load the account") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Auth service is unavailable") from exc
