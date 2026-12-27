"""Authenticated reads of email-owned evidence used in client requirements."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


async def client_commercial_evidence(requirement_id: str, trainer_id: str = "") -> list[dict]:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/emails/internal/commercial-evidence/{requirement_id}",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                params={"trainer_id": trainer_id} if trainer_id else None,
            )
        response.raise_for_status()
        payload = response.json()
        rows = payload.get("items") if isinstance(payload, dict) else []
        return [item for item in rows if isinstance(item, dict)] if isinstance(rows, list) else []
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service rejected the commercial evidence request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def retry_client_handoff_emails(requirement_id: str) -> None:
    await _post_internal(f"/api/v1/emails/internal/requirements/{requirement_id}/retry-client-handoff")


async def mark_requirement_source_deleted(
    requirement_id: str,
    *,
    source_email_id: str = "",
    gmail_message_id: str = "",
) -> None:
    await _post_internal(
        f"/api/v1/emails/internal/requirements/{requirement_id}/mark-source-deleted",
        {"source_email_id": source_email_id, "gmail_message_id": gmail_message_id},
    )


async def _post_internal(path: str, payload: dict | None = None) -> None:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}{path}",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json=payload or {},
            )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service rejected the requirement update") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc
