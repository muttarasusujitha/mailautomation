"""Internal calls to email-owned communication records."""

import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from app.config import get_settings


async def get_client_messages_for_trainer(requirement_id: str, trainer_id: str, trainer_email: str, *, limit: int = 10) -> list[dict]:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/client-messages/{requirement_id}",
                headers={"X-Internal-Service-Token": token},
                params={"trainer_id": trainer_id, "trainer_email": trainer_email, "limit": max(1, min(int(limit), 20))},
            )
        response.raise_for_status()
        rows = response.json().get("items") or []
        return [row for row in rows if isinstance(row, dict)]
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not load trainer evidence messages") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def get_client_message(email_id: str, *, include_attachments: bool = False) -> dict:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/client-messages/by-email-id/{email_id}",
                headers={"X-Internal-Service-Token": token},
                params={"include_attachments": include_attachments},
            )
        response.raise_for_status()
        result = response.json()
        return result.get("message") if isinstance(result, dict) and isinstance(result.get("message"), dict) else {}
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not load the source message") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def get_requirement_email_timeline(requirement_id: str, *, limit: int = 500) -> list[dict]:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=25) as client:
            response = await client.get(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/requirement-timeline/{requirement_id}",
                headers={"X-Internal-Service-Token": token},
                params={"limit": max(1, min(int(limit), 500))},
            )
        response.raise_for_status()
        rows = response.json().get("items") or []
        return [row for row in rows if isinstance(row, dict)]
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not load requirement communications") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def get_trainer_email_timeline(trainer_email: str, *, limit: int = 200) -> list[dict]:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/trainer-timeline/{trainer_email}",
                headers={"X-Internal-Service-Token": token},
                params={"limit": max(1, min(int(limit), 300))},
            )
        response.raise_for_status()
        rows = response.json().get("items") or []
        return [row for row in rows if isinstance(row, dict)]
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not load trainer communication history") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def get_trainer_email_logs_by_id(trainer_id: str, *, limit: int = 200) -> list[dict]:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/trainer-id-timeline/{trainer_id}",
                headers={"X-Internal-Service-Token": token},
                params={"limit": max(1, min(int(limit), 300))},
            )
        response.raise_for_status()
        rows = response.json().get("items") or []
        return [row for row in rows if isinstance(row, dict)]
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not load trainer communication history") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def get_delivery_status(idempotency_key: str) -> dict:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/delivery-status/{idempotency_key}",
                headers={"X-Internal-Service-Token": token},
            )
        response.raise_for_status()
        return response.json().get("item") or {}
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not confirm delivery status") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def update_delivery_log(email_id: str, fields: dict) -> None:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.patch(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/delivery-log/{email_id}",
                headers={"X-Internal-Service-Token": token},
                json=jsonable_encoder({"fields": fields}),
            )
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not update the delivery record") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def list_interview_schedules(reminder_id: str = "", *, limit: int = 200) -> list[dict]:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/interview-schedules",
                headers={"X-Internal-Service-Token": token},
                params={"reminder_id": reminder_id, "limit": max(1, min(int(limit), 300))},
            )
        response.raise_for_status()
        rows = response.json().get("items") or []
        return [row for row in rows if isinstance(row, dict)]
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not load interview schedules") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def update_interview_schedule(reminder_id: str, fields: dict) -> bool:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.patch(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/interview-schedules/{reminder_id}",
                headers={"X-Internal-Service-Token": token},
                json=jsonable_encoder({"fields": fields}),
            )
        response.raise_for_status()
        return bool(response.json().get("updated"))
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not update interview schedule") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def purge_trainer_email_logs(trainer_ids: list[str], emails: list[str]) -> int:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/purge-trainer-logs",
                headers={"X-Internal-Service-Token": token},
                json=jsonable_encoder({"trainer_ids": trainer_ids, "emails": emails}),
            )
        response.raise_for_status()
        return int(response.json().get("deleted") or 0)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not remove trainer communication history") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc


async def count_trainer_email_logs(trainer_ids: list[str]) -> int:
    settings = get_settings()
    token = settings.INTERNAL_SERVICE_TOKEN.strip()
    if not token:
        raise HTTPException(503, "Email service access is not configured")
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(
                f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/internal/scheduler/trainer-log-count",
                headers={"X-Internal-Service-Token": token},
                json=jsonable_encoder({"trainer_ids": trainer_ids}),
            )
        response.raise_for_status()
        return int(response.json().get("count") or 0)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Email service could not count trainer communication history") from exc
    except httpx.RequestError as exc:
        raise HTTPException(503, "Email service is unavailable") from exc
