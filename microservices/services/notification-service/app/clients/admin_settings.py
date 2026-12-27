"""Authenticated access to global settings owned by auth-service."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def get_admin_settings_section(section: str) -> dict:
    if section not in {"twilioCfg", "teamsDirectCfg", "teamsCfg"}:
        raise HTTPException(422, "Unsupported admin settings section")
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Auth service settings access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                f"{settings.AUTH_SERVICE_URL.rstrip('/')}/api/v1/internal/admin-settings/{section}",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
        response.raise_for_status()
        result = response.json()
        value = result.get(section) if isinstance(result, dict) else None
        return value if isinstance(value, dict) else {}
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Auth service could not load notification settings") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Auth service is unavailable") from exc


async def update_teams_tokens(fields: dict) -> None:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Auth service settings access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.patch(
                f"{settings.AUTH_SERVICE_URL.rstrip('/')}/api/v1/internal/admin-settings/teams-direct",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN}, json=fields,
            )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Auth service rejected the Teams token update") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Auth service is unavailable") from exc
