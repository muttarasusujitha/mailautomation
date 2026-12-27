"""Internal dashboard read contracts exposed by domain-owning services."""
from datetime import datetime

import httpx
from fastapi import HTTPException

from app.config import get_settings


async def _get(base_url: str, path: str, *, params: dict) -> dict:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Internal service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.get(
                f"{base_url.rstrip('/')}{path}",
                params=params,
                headers={"X-Internal-Service-Token": token},
            )
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, dict):
            raise HTTPException(502, "Domain service returned an invalid dashboard summary")
        return payload
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "A domain service rejected its dashboard summary request") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "A domain service is unavailable for dashboard summary") from exc


async def requirements_summary(since: datetime) -> dict:
    settings = get_settings()
    return await _get(
        settings.CLIENT_REQUIREMENTS_SERVICE_URL,
        "/api/v1/requirements/internal/dashboard-summary",
        params={"since": since.isoformat()},
    )


async def requirements_analytics(start_at: datetime, end_at: datetime, requirement_ids: list[str] | None = None) -> dict:
    settings = get_settings()
    params = {"start_at": start_at.isoformat(), "end_at": end_at.isoformat()}
    for requirement_id in requirement_ids or []:
        params.setdefault("requirement_ids", [])
        params["requirement_ids"].append(requirement_id)
    return await _get(
        settings.CLIENT_REQUIREMENTS_SERVICE_URL,
        "/api/v1/requirements/internal/dashboard-analytics",
        params=params,
    )


async def trainer_summary(since: datetime) -> dict:
    settings = get_settings()
    return await _get(
        settings.TRAINER_SERVICE_URL,
        "/api/v1/trainers/internal/dashboard-summary",
        params={"since": since.isoformat()},
    )


async def trainer_analytics() -> dict:
    settings = get_settings()
    return await _get(
        settings.TRAINER_SERVICE_URL,
        "/api/v1/trainers/internal/dashboard-analytics",
        params={},
    )


async def resume_summary(since: datetime) -> dict:
    settings = get_settings()
    return await _get(
        settings.RESUME_EVIDENCE_SERVICE_URL,
        "/api/v1/resume-uploads/internal/dashboard-summary",
        params={"since": since.isoformat()},
    )


async def client_lead_summary(since: datetime) -> dict:
    settings = get_settings()
    return await _get(
        settings.LINKEDIN_SERVICE_URL,
        "/api/v1/client-leads/internal/dashboard-summary",
        params={"since": since.isoformat()},
    )


async def trainer_lead_summary(since: datetime) -> dict:
    settings = get_settings()
    return await _get(
        settings.LINKEDIN_SERVICE_URL,
        "/api/v1/trainer-profile-leads/internal/dashboard-summary",
        params={"since": since.isoformat()},
    )


async def email_summary(since: datetime, today_start: datetime) -> dict:
    settings = get_settings()
    return await _get(
        settings.EMAIL_SERVICE_URL,
        "/api/v1/emails/internal/dashboard-summary",
        params={"since": since.isoformat(), "today_start": today_start.isoformat()},
    )


async def email_analytics(start_at: datetime, end_at: datetime) -> dict:
    settings = get_settings()
    return await _get(
        settings.EMAIL_SERVICE_URL,
        "/api/v1/emails/internal/dashboard-analytics",
        params={"start_at": start_at.isoformat(), "end_at": end_at.isoformat()},
    )


async def whatsapp_analytics(start_at: datetime, end_at: datetime) -> dict:
    settings = get_settings()
    return await _get(
        settings.NOTIFICATION_SERVICE_URL,
        "/api/v1/internal/notifications/whatsapp/metrics",
        params={"start_at": start_at.isoformat(), "end_at": end_at.isoformat()},
    )


async def ai_usage_logs(start_at: datetime, end_at: datetime) -> dict:
    settings = get_settings()
    return await _get(
        settings.INTELLIGENCE_SERVICE_URL,
        "/api/v1/internal/ai-usage",
        params={"start_at": start_at.isoformat(), "end_at": end_at.isoformat(), "limit": 10000},
    )


async def expense_logs(start_at: datetime, end_at: datetime) -> dict:
    settings = get_settings()
    return await _get(
        settings.COST_LEDGER_SERVICE_URL,
        "/api/v1/cost-ledger/internal/expenses",
        params={"start_at": start_at.isoformat(), "end_at": end_at.isoformat(), "limit": 10000},
    )


async def whatsapp_summary() -> dict:
    settings = get_settings()
    return await _get(
        settings.NOTIFICATION_SERVICE_URL,
        "/api/v1/internal/notifications/whatsapp/metrics",
        params={},
    )
