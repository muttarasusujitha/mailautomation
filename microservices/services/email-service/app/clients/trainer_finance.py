"""Authenticated finance-approval contracts owned by trainer-service."""
from urllib.parse import quote

import httpx
from fastapi.encoders import jsonable_encoder
from fastapi import HTTPException

from app.config import get_settings


async def _request(method: str, path: str, *, payload: dict | None = None) -> dict:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(503, "Trainer finance access is not configured")
    url = f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/finance/internal/approvals/{path.lstrip('/')}"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(
                method, url,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json=jsonable_encoder(payload),
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Trainer service returned an invalid finance response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(503, "Trainer service rejected the finance request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Trainer service is unavailable for finance requests") from exc


async def ensure_trainer_po_approval(document: dict) -> dict:
    result = await _request("POST", "ensure-trainer-po", payload={
        "finance_id": document.get("finance_id"), "document": document,
    })
    return result.get("approval") or {}


async def get_finance_approval_by_source_email(source_email_id: str) -> dict:
    result = await _request("GET", f"by-source-email/{quote(source_email_id, safe='')}")
    return result.get("approval") or {}


async def upsert_email_finance_approval(fields: dict) -> dict:
    result = await _request("PUT", "from-email", payload={"fields": fields})
    return result.get("approval") or {}


async def patch_finance_approval(
    finance_id: str, fields: dict, *, unless_invoice_sent: bool = False,
) -> None:
    await _request("PATCH", quote(finance_id, safe=""), payload={
        "fields": fields, "unless_invoice_sent": unless_invoice_sent,
    })
