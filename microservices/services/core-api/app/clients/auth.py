"""Internal client for account data owned by auth-service."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


def _headers() -> dict[str, str]:
    token = get_settings().INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(503, "Internal auth-service access is not configured")
    return {"X-Internal-Service-Token": token}


async def get_user(user_id: str) -> dict | None:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                f"{settings.AUTH_SERVICE_URL.rstrip('/')}/api/v1/internal/users/{user_id}",
                headers=_headers(),
            )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Auth service could not load the account") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Auth service is unavailable") from exc


async def patch_user(user_id: str, **changes) -> dict:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.patch(
                f"{settings.AUTH_SERVICE_URL.rstrip('/')}/api/v1/internal/users/{user_id}",
                headers=_headers(),
                json=changes,
            )
        if response.status_code == 409:
            raise HTTPException(409, "Account changed while this request was being processed")
        response.raise_for_status()
        return response.json()
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Auth service could not update the account") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Auth service is unavailable") from exc
