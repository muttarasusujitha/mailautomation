"""Authenticated read contracts for recipient-safety decisions."""
import httpx
from fastapi import HTTPException
from urllib.parse import quote

from app.config import get_settings


async def _get(url: str, *, params: dict | None = None) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Workflow context access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                params=params,
            )
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Workflow service returned an invalid response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Workflow service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Workflow service is unavailable") from exc


async def sync_availability_reservations(
    requirement_id: str, trainer_id: str, requirement: dict,
) -> tuple[bool, str, list]:
    """Ask trainer-service, the reservation owner, to reserve the selected dates."""
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Workflow context access is not configured")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/availability-reservations",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json={
                    "requirement_id": requirement_id,
                    "trainer_id": trainer_id,
                    "requirement": requirement,
                },
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Trainer service returned an invalid reservation response")
        return (
            bool(result.get("acquired")),
            str(result.get("status") or "dates_unconfirmed"),
            result.get("reserved_dates") if isinstance(result.get("reserved_dates"), list) else [],
        )
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Trainer service rejected the reservation request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service is unavailable for reservation checks") from exc


async def get_requirement(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-id/{requirement_id}"
    )
    return result.get("requirement") or {}


async def get_requirement_by_source_email(email_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-source-email/"
        f"{quote(email_id, safe='')}"
    )
    return result.get("requirement") or {}


async def find_requirement_reply_match(client_email: str, technology: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/reply-match",
        params={"client_email": client_email, "technology": technology},
    )
    return result.get("requirement") or {}


async def get_deleted_requirement_identity(**identity: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/deleted-identity",
        params={key: value for key, value in identity.items() if value},
    )
    return result.get("deleted_requirement") or {}


async def restore_deleted_source_identity(email_id: str) -> None:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Requirement service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/deleted-identity/restore-source",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json={"source_email_id": email_id},
            )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Requirement service rejected the deleted-source update") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Requirement service is unavailable") from exc


async def get_generation_mode() -> str:
    settings = get_settings()
    result = await _get(
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/generation-mode"
    )
    mode = str(result.get("generation_mode") or "template").strip().lower()
    return mode if mode in {"ai", "template"} else "template"


async def get_requirement_by_client_email(email: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-client-email",
        params={"email": email},
    )
    return result.get("requirement") or {}


async def update_requirement_finance_status(requirement_id: str, updates: dict) -> None:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Workflow context access is not configured")
    url = (
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/"
        f"internal/by-id/{requirement_id}/finance-status"
    )
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.patch(
                url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json=updates,
            )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Requirement service rejected the finance update") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Requirement service is unavailable") from exc


async def update_requirement_email_workflow_state(
    requirement_id: str, updates: dict, *, only_if: dict | None = None, not_equal: dict | None = None,
) -> bool:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Workflow context access is not configured")
    url = (
        f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/"
        f"internal/by-id/{requirement_id}/email-workflow-state"
    )
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.patch(
                url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json={"set": updates, "only_if": only_if or {}, "not_equal": not_equal or {}},
            )
            response.raise_for_status()
            result = response.json()
        return bool(result.get("updated")) if isinstance(result, dict) else False
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Requirement service rejected the email workflow update") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Requirement service is unavailable") from exc


async def get_shortlist(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/by-requirement/{requirement_id}"
    )
    return result.get("shortlist") or {}


async def get_active_slot_context_by_trainer_email(email: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/active-slot-context",
        params={"trainer_email": email},
    )
    return result if isinstance(result, dict) else {}


async def update_shortlist_trainer_state(
    requirement_id: str, trainer_id: str, updates: dict, *, only_if: dict | None = None,
    shortlist_updates: dict | None = None, not_equal: dict | None = None, increments: dict | None = None,
) -> bool:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Trainer service access is not configured")
    url = (
        f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/by-requirement/"
        f"{requirement_id}/trainer/{trainer_id}/state"
    )
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.patch(
                url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json={
                    "set": updates, "only_if": only_if or {}, "not_equal": not_equal or {},
                    "shortlist_set": shortlist_updates or {}, "inc": increments or {},
                },
            )
        response.raise_for_status()
        result = response.json()
        return bool(result.get("matched")) if isinstance(result, dict) else False
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Trainer service rejected the shortlist update") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service is unavailable") from exc


async def claim_client_schedule_delivery(requirement_id: str, trainer_id: str, meeting_link: str, claimed_at) -> bool:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Trainer service access is not configured")
    url = (
        f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/by-requirement/"
        f"{requirement_id}/trainer/{trainer_id}/client-schedule-claim"
    )
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json={"meeting_link": meeting_link, "claimed_at": claimed_at.isoformat()},
            )
        response.raise_for_status()
        result = response.json()
        return bool(result.get("claimed")) if isinstance(result, dict) else False
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Trainer service rejected the schedule claim") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service is unavailable for schedule claim") from exc


async def get_trainer(trainer_id: str) -> dict:
    settings = get_settings()
    result = await _get(
        f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/trainers/internal/by-id/{trainer_id}"
    )
    return result.get("trainer") or {}
