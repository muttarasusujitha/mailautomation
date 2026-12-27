"""Authenticated email-owner reads for LinkedIn lead enrichment."""
import httpx

from app.config import get_settings


async def inbound_sender_candidates(name: str, limit: int = 20) -> list[dict]:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise RuntimeError("INTERNAL_SERVICE_TOKEN is required for email lookup")
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(
            f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/trainer-email-candidates",
            params={"name": name, "limit": max(1, min(limit, 50))},
            headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
        )
        response.raise_for_status()
        result = response.json()
    items = result.get("items") if isinstance(result, dict) else None
    return items if isinstance(items, list) else []


async def unprocessed_client_email_count() -> int:
    """Ask email-service for the inbox count used by the discovery status message."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise RuntimeError("INTERNAL_SERVICE_TOKEN is required for email lookup")
    async with httpx.AsyncClient(timeout=10) as client:
        response = await client.get(
            f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/client-leads/unprocessed-count",
            headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
        )
        response.raise_for_status()
        result = response.json()
    if not isinstance(result, dict):
        raise RuntimeError("Email service returned an invalid discovery count")
    return int(result.get("unprocessed_count", 0))
