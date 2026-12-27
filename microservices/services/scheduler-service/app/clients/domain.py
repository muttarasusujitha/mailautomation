"""Authenticated scheduler reads and claims against domain owners."""
from uuid import uuid4

import httpx
from fastapi import HTTPException

from app.config import get_settings


async def _request(method: str, url: str, *, params: dict | None = None, json: dict | None = None) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Scheduler domain access is not configured")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.request(
                method, url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                params=params, json=json,
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Domain service returned an invalid response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {}
        raise HTTPException(503, "Domain service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Domain service is unavailable") from exc


async def get_requirement(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-id/{requirement_id}"
    )
    return result.get("requirement") or {}


async def get_shortlist(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/by-requirement/{requirement_id}"
    )
    return result.get("shortlist") or {}


async def get_interview_trainer_phone(*, reminder_id: str = "", email_id: str = "") -> str:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.INTERVIEW_SERVICE_URL.rstrip('/')}/api/v1/interview-reminders/internal/trainer-phone",
        params={"reminder_id": reminder_id, "email_id": email_id},
    )
    return str(result.get("trainer_phone") or "").strip()


async def due_whatsapp_interview_reminders(*, now, window_end, stale_before, limit: int = 100) -> list[dict]:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/whatsapp-interview-reminders/due",
        params={
            "now": now.isoformat(),
            "window_end": window_end.isoformat(),
            "stale_before": stale_before.isoformat(),
            "limit": limit,
        },
    )
    return result.get("items") or []


async def claim_whatsapp_interview_reminder(*, email_id: str, interview_at, now, window_end, stale_before) -> str | None:
    settings = get_settings()
    claim_id = str(uuid4())
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/whatsapp-interview-reminders/claim",
        json={
            "email_id": email_id,
            "claim_id": claim_id,
            "interview_at": interview_at.isoformat() if hasattr(interview_at, "isoformat") else str(interview_at),
            "now": now.isoformat(),
            "window_end": window_end.isoformat(),
            "stale_before": stale_before.isoformat(),
        },
    )
    return claim_id if result.get("claimed") else None


async def complete_whatsapp_interview_reminder(*, email_id: str, claim_id: str, interview_at, now, status: str) -> bool:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/whatsapp-interview-reminders/complete",
        json={
            "email_id": email_id,
            "claim_id": claim_id,
            "interview_at": interview_at.isoformat() if hasattr(interview_at, "isoformat") else str(interview_at),
            "now": now.isoformat(),
            "status": status,
        },
    )
    return bool(result.get("updated"))


async def due_meet_start_notices(*, now, max_retries: int = 3, limit: int = 100) -> list[dict]:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/meet-start-notices/due",
        params={"now": now.isoformat(), "max_retries": max_retries, "limit": limit},
    )
    return result.get("items") or []


async def claim_meet_start_notice(*, email_id: str, interview_at, now, stale_before, claim_id: str,
                                  max_retries: int = 3) -> bool:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/meet-start-notices/claim",
        json={
            "email_id": email_id,
            "interview_at": interview_at.isoformat() if hasattr(interview_at, "isoformat") else str(interview_at),
            "now": now.isoformat(),
            "stale_before": stale_before.isoformat(),
            "claim_id": claim_id,
            "max_retries": max_retries,
        },
    )
    return bool(result.get("claimed"))


async def complete_meet_start_notice(*, email_id: str, claim_id: str, now, success: bool,
                                     retry_count: int, retry_after=None, error: str = "") -> bool:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/meet-start-notices/complete",
        json={
            "email_id": email_id,
            "claim_id": claim_id,
            "now": now.isoformat(),
            "success": success,
            "retry_count": retry_count,
            "retry_after": retry_after.isoformat() if retry_after else None,
            "error": error,
        },
    )
    return bool(result.get("updated"))


async def due_no_show_notices(*, now, due_before, oldest_after, limit: int = 100) -> list[dict]:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/no-show-notices/due",
        params={
            "now": now.isoformat(),
            "due_before": due_before.isoformat(),
            "oldest_after": oldest_after.isoformat(),
            "limit": limit,
        },
    )
    return result.get("items") or []


async def claim_no_show_notice(*, email_id: str, claim_id: str, now, due_before, oldest_after, stale_before) -> dict:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/no-show-notices/claim",
        json={
            "email_id": email_id,
            "claim_id": claim_id,
            "now": now.isoformat(),
            "due_before": due_before.isoformat(),
            "oldest_after": oldest_after.isoformat(),
            "stale_before": stale_before.isoformat(),
        },
    )
    return result if result.get("claimed") else {}


async def complete_no_show_notice(*, email_id: str, claim_id: str = "", now, updates: dict) -> bool:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/no-show-notices/complete",
        json={
            "email_id": email_id,
            "claim_id": claim_id,
            "now": now.isoformat(),
            "updates": {
                key: value.isoformat() if hasattr(value, "isoformat") else value
                for key, value in updates.items()
            },
        },
    )
    return bool(result.get("updated"))


async def suppress_no_show_followups(*, requirement_id: str, trainer_id: str, now) -> None:
    settings = get_settings()
    await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/no-show-notices/suppress-followups",
        json={"requirement_id": requirement_id, "trainer_id": trainer_id, "now": now.isoformat()},
    )


async def due_toc_corrections(*, recent_cutoff, retry_before, limit: int = 25) -> list[dict]:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/toc-corrections/due",
        params={"recent_cutoff": recent_cutoff.isoformat(), "retry_before": retry_before.isoformat(), "limit": limit},
    )
    return result.get("items") or []


async def claim_toc_correction(*, email_id: str, claim_id: str, now, recent_cutoff, retry_before) -> bool:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/toc-corrections/claim",
        json={
            "email_id": email_id,
            "claim_id": claim_id,
            "now": now.isoformat(),
            "recent_cutoff": recent_cutoff.isoformat(),
            "retry_before": retry_before.isoformat(),
        },
    )
    return bool(result.get("claimed"))


async def complete_toc_correction(*, email_id: str, claim_id: str, now, status: str,
                                  correction_email_id: str = "", error: str = "") -> bool:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/toc-corrections/complete",
        json={
            "email_id": email_id,
            "claim_id": claim_id,
            "now": now.isoformat(),
            "status": status,
            "toc_correction_email_id": correction_email_id,
            "error": error,
        },
    )
    return bool(result.get("updated"))


async def due_trainer_followups(*, stage: str, cutoff, oldest_after, stale_before, limit: int = 200) -> list[dict]:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/trainer-followups/due",
        params={
            "stage": stage,
            "cutoff": cutoff.isoformat(),
            "oldest_after": oldest_after.isoformat(),
            "stale_before": stale_before.isoformat(),
            "limit": limit,
        },
    )
    return result.get("items") or []


async def claim_trainer_followup(*, stage: str, email_id: str, claim_id: str, now,
                                 cutoff, oldest_after, stale_before) -> bool:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/trainer-followups/claim",
        json={
            "stage": stage,
            "email_id": email_id,
            "claim_id": claim_id,
            "now": now.isoformat(),
            "cutoff": cutoff.isoformat(),
            "oldest_after": oldest_after.isoformat(),
            "stale_before": stale_before.isoformat(),
        },
    )
    return bool(result.get("claimed"))


async def complete_trainer_followup(*, stage: str, email_id: str, claim_id: str, now, success: bool) -> bool:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/trainer-followups/complete",
        json={"stage": stage, "email_id": email_id, "claim_id": claim_id, "now": now.isoformat(), "success": success},
    )
    return bool(result.get("updated"))


async def original_followup_reply_exists(*, requirement_id: str, recipient: str) -> bool:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/trainer-followups/original-reply",
        params={"requirement_id": requirement_id, "recipient": recipient},
    )
    return bool(result.get("replied"))


async def original_followup_trainer(*, requirement_id: str, recipient: str) -> dict:
    settings = get_settings()
    return await _request(
        "GET", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/trainer-followups/original-trainer",
        params={"requirement_id": requirement_id, "recipient": recipient},
    )


async def get_scheduler_settings() -> dict:
    settings = get_settings()
    return await _request(
        "GET", f"{settings.AUTH_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler-settings",
    )


async def get_gmail_cooldown(*, now, cooldown_hours: int = 6) -> dict:
    settings = get_settings()
    return await _request(
        "GET", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/gmail-cooldown",
        params={"now": now.isoformat(), "cooldown_hours": cooldown_hours},
    )


async def record_gmail_cooldown(*, retry_after, error_message: str, now) -> bool:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/gmail-cooldown",
        json={"retry_after": retry_after.isoformat(), "error_message": error_message[:1000], "now": now.isoformat()},
    )
    return bool(result.get("recorded"))


async def cleanup_processed_email_logs(*, days_old: int = 90) -> dict:
    settings = get_settings()
    return await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/cleanup-logs",
        json={"days_old": days_old},
    )


async def create_email_test_log(payload: dict) -> dict:
    settings = get_settings()
    return await _request(
        "POST", f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/test-log",
        json=payload,
    )


async def mark_interview_no_show(requirement_id: str, trainer_id: str) -> None:
    settings = get_settings()
    await _request(
        "POST", f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/interview-no-show",
        json={"requirement_id": requirement_id, "trainer_id": trainer_id},
    )


async def mail1_retry_candidates(retry_before, stale_claim_before, limit: int = 100) -> list[dict]:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/mail1-retry-candidates",
        params={
            "retry_before": retry_before.isoformat(),
            "stale_claim_before": stale_claim_before.isoformat(),
            "limit": limit,
        },
    )
    return result.get("items") or []


async def claim_mail1_retry(requirement_id: str, trainer_id: str, *, now, retry_before, stale_claim_before) -> str | None:
    settings = get_settings()
    claim_id = str(uuid4())
    result = await _request(
        "POST", f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/mail1-retry/claim",
        json={
            "requirement_id": requirement_id,
            "trainer_id": trainer_id,
            "claim_id": claim_id,
            "now": now.isoformat(),
            "retry_before": retry_before.isoformat(),
            "stale_claim_before": stale_claim_before.isoformat(),
        },
    )
    return claim_id if result.get("claimed") else None


async def release_mail1_retry(requirement_id: str, trainer_id: str, claim_id: str) -> None:
    settings = get_settings()
    await _request(
        "POST", f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/mail1-retry/release",
        json={"requirement_id": requirement_id, "trainer_id": trainer_id, "claim_id": claim_id},
    )
