"""Internal contracts for finance data owned by PO and invoice services."""
from datetime import datetime
from typing import Any

import httpx
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder

from app.config import get_settings


def _headers() -> dict[str, str]:
    token = get_settings().INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(503, "Finance service access is not configured")
    return {"X-Internal-Service-Token": token}


async def _request(url: str, method: str = "GET", *, params: dict | None = None, json: dict | None = None) -> dict:
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(method, url, headers=_headers(), params=params, json=jsonable_encoder(json) if json is not None else None)
        if response.status_code == 404:
            raise HTTPException(404, "Finance record not found")
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Finance service returned an invalid response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Finance service is unavailable") from exc


async def purchase_order_for_requirement(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _request(
        f"{settings.PURCHASE_ORDER_SERVICE_URL.rstrip('/')}/api/v1/purchase-orders/internal/by-requirement/{requirement_id}"
    )
    return result.get("purchase_order") or {}


async def invoice_for_requirement(requirement_id: str) -> dict:
    settings = get_settings()
    result = await _request(
        f"{settings.INVOICE_SERVICE_URL.rstrip('/')}/api/v1/invoices/internal/by-requirement/{requirement_id}"
    )
    return result.get("invoice") or {}


async def finance_documents_for_requirements(requirement_ids: list[str]) -> tuple[dict[str, dict], dict[str, dict]]:
    """Batch owner-service reads for one bounded client-pipeline page."""
    if not requirement_ids:
        return {}, {}
    settings = get_settings()
    payload = {"requirement_ids": requirement_ids}
    purchase_orders = await _request(
        f"{settings.PURCHASE_ORDER_SERVICE_URL.rstrip('/')}/api/v1/purchase-orders/internal/by-requirements",
        "POST", json=payload,
    )
    invoices = await _request(
        f"{settings.INVOICE_SERVICE_URL.rstrip('/')}/api/v1/invoices/internal/by-requirements",
        "POST", json=payload,
    )
    return purchase_orders.get("purchase_orders") or {}, invoices.get("invoices") or {}


async def update_purchase_order(po_id: str, updates: dict[str, Any]) -> dict:
    settings = get_settings()
    result = await _request(
        f"{settings.PURCHASE_ORDER_SERVICE_URL.rstrip('/')}/api/v1/purchase-orders/internal/{po_id}",
        "PATCH",
        json=updates,
    )
    return result.get("purchase_order") or {}


async def purchase_order_dashboard(start_at: datetime, end_at: datetime) -> dict:
    settings = get_settings()
    return await _request(
        f"{settings.PURCHASE_ORDER_SERVICE_URL.rstrip('/')}/api/v1/purchase-orders/internal/dashboard/summary",
        params={"start_at": start_at.isoformat(), "end_at": end_at.isoformat()},
    )
