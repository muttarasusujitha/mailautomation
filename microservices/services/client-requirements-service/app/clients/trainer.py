"""Authenticated contracts for trainer-owned selection state."""
import httpx
from fastapi import HTTPException

from app.config import get_settings


def _headers() -> dict[str, str]:
    token = get_settings().INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(503, "Trainer service access is not configured")
    return {"X-Internal-Service-Token": token}


async def select_shortlist_trainer(requirement_id: str, trainer_id: str, trainer_name: str = "") -> dict:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.patch(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/by-requirement/"
                f"{requirement_id}/selection",
                headers=_headers(),
                json={"trainer_id": trainer_id, "trainer_name": trainer_name},
            )
        response.raise_for_status()
        result = response.json()
        return result if isinstance(result, dict) else {}
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Trainer service rejected the selection update") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service is unavailable") from exc


async def get_shortlist(requirement_id: str) -> dict:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/by-requirement/{requirement_id}",
                headers=_headers(),
            )
        if response.status_code == 404:
            return {}
        response.raise_for_status()
        result = response.json()
        return result.get("shortlist") or {} if isinstance(result, dict) else {}
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Trainer service rejected the shortlist lookup") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service is unavailable") from exc


async def delete_requirement_trainer_state(requirement_id: str) -> None:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.delete(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/by-requirement/{requirement_id}",
                headers=_headers(),
            )
        response.raise_for_status()
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Trainer service rejected requirement cleanup") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service is unavailable") from exc


async def sync_trainer_availability(requirement_id: str, trainer_id: str, requirement: dict) -> tuple[bool, str, list[str]]:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/availability-reservations",
                headers=_headers(),
                json={"requirement_id": requirement_id, "trainer_id": trainer_id, "requirement": requirement},
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or not isinstance(result.get("acquired"), bool):
            raise HTTPException(502, "Trainer service returned an invalid reservation result")
        dates = result.get("reserved_dates")
        return result["acquired"], str(result.get("status") or ""), dates if isinstance(dates, list) else []
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Trainer service rejected the availability reservation") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service is unavailable") from exc


async def approve_trainer_profile(trainer_id: str) -> None:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.patch(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/trainers/internal/by-id/{trainer_id}/approve-profile",
                headers=_headers(),
            )
        response.raise_for_status()
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(404, "Trainer not found") from exc
        raise HTTPException(503, "Trainer service rejected profile approval") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service is unavailable") from exc
