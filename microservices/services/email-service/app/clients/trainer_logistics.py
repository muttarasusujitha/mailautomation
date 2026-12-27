"""Authenticated logistics-query contracts owned by trainer-service."""
from urllib.parse import quote

import httpx
from fastapi.encoders import jsonable_encoder
from fastapi import HTTPException

from app.config import get_settings


async def _request(method: str, path: str, *, payload: dict | None = None, params: dict | None = None) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Trainer logistics access is not configured")
    base_url = f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/logistics-queries"
    url = f"{base_url}/{path.lstrip('/')}" if path else base_url
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(
                method, url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json=jsonable_encoder(payload),
                params=params,
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Trainer service returned an invalid logistics response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Trainer service rejected the logistics request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service is unavailable for logistics requests") from exc


async def create_logistics_query(document: dict) -> None:
    await _request("POST", "", payload=document)


async def get_open_client_logistics_query(
    client_email: str, *, requirement_id: str = "", trainer_id: str = "",
) -> dict:
    result = await _request("GET", "open-client", params={
        "client_email": client_email, "requirement_id": requirement_id, "trainer_id": trainer_id,
    })
    return result.get("query") or {}


async def patch_logistics_query(query_id: str, fields: dict) -> None:
    await _request("PATCH", f"by-id/{quote(query_id, safe='')}", payload={"fields": fields})


async def patch_matching_logistics_query(filters: dict, fields: dict) -> None:
    await _request("PATCH", "match", payload={"filters": filters, "fields": fields})


async def record_initial_logistics_query(fields: dict) -> None:
    await _request("PUT", "initial", payload={"fields": fields})
