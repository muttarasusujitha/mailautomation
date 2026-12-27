"""Internal HTTP clients for purchase-order and invoice service contracts."""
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


async def _request(method: str, url: str, *, json: dict | None = None, params: dict | None = None) -> dict:
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.request(
                method, url, headers=_headers(), params=params,
                json=jsonable_encoder(json) if json is not None else None,
            )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise HTTPException(502, "Finance service returned an invalid response")
        return result
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {}
        raise HTTPException(503, "Finance service rejected the request") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Finance service is unavailable") from exc


async def get_purchase_order(po_id: str) -> dict:
    settings = get_settings()
    result = await _request("GET", f"{settings.PURCHASE_ORDER_SERVICE_URL.rstrip('/')}/api/v1/purchase-orders/internal/{po_id}")
    return result.get("purchase_order") or {}


async def get_purchase_order_by_finance(finance_id: str) -> dict:
    settings = get_settings()
    result = await _request("GET", f"{settings.PURCHASE_ORDER_SERVICE_URL.rstrip('/')}/api/v1/purchase-orders/internal/by-finance/{finance_id}")
    return result.get("purchase_order") or {}


async def upsert_purchase_order(document: dict[str, Any]) -> dict:
    settings = get_settings()
    po_id = str(document.get("po_id") or "")
    if not po_id:
        raise HTTPException(422, "Purchase order ID is required")
    result = await _request("PUT", f"{settings.PURCHASE_ORDER_SERVICE_URL.rstrip('/')}/api/v1/purchase-orders/internal/{po_id}", json=document)
    purchase_order = result.get("purchase_order") or {}
    if not purchase_order:
        raise HTTPException(502, "Purchase order service did not persist the document")
    return purchase_order


async def update_purchase_order(po_id: str, updates: dict[str, Any]) -> dict:
    settings = get_settings()
    result = await _request("PATCH", f"{settings.PURCHASE_ORDER_SERVICE_URL.rstrip('/')}/api/v1/purchase-orders/internal/{po_id}", json=updates)
    purchase_order = result.get("purchase_order") or {}
    if not purchase_order:
        raise HTTPException(404, "Purchase order not found")
    return purchase_order


async def get_invoice(invoice_id: str) -> dict:
    settings = get_settings()
    result = await _request("GET", f"{settings.INVOICE_SERVICE_URL.rstrip('/')}/api/v1/invoices/internal/{invoice_id}")
    return result.get("invoice") or {}


async def get_invoice_by_purchase_order(po_id: str) -> dict:
    settings = get_settings()
    result = await _request(
        "GET",
        f"{settings.INVOICE_SERVICE_URL.rstrip('/')}/api/v1/invoices/internal/by-purchase-order/{po_id}",
    )
    return result.get("invoice") or {}


async def get_invoice_by_finance(finance_id: str, *, include_lab: bool = False) -> dict:
    settings = get_settings()
    result = await _request(
        "GET", f"{settings.INVOICE_SERVICE_URL.rstrip('/')}/api/v1/invoices/internal/by-finance/{finance_id}",
        params={"include_lab": include_lab},
    )
    return result.get("invoice") or {}


async def upsert_invoice(document: dict[str, Any]) -> dict:
    settings = get_settings()
    invoice_id = str(document.get("invoice_id") or "")
    if not invoice_id:
        raise HTTPException(422, "Invoice ID is required")
    result = await _request("PUT", f"{settings.INVOICE_SERVICE_URL.rstrip('/')}/api/v1/invoices/internal/{invoice_id}", json=document)
    invoice = result.get("invoice") or {}
    if not invoice:
        raise HTTPException(502, "Invoice service did not persist the document")
    return invoice


async def update_invoice(invoice_id: str, updates: dict[str, Any]) -> dict:
    settings = get_settings()
    result = await _request("PATCH", f"{settings.INVOICE_SERVICE_URL.rstrip('/')}/api/v1/invoices/internal/{invoice_id}", json=updates)
    invoice = result.get("invoice") or {}
    if not invoice:
        raise HTTPException(404, "Invoice not found")
    return invoice


async def create_lab_invoice(requirement_id: str, *, lab_amount: float, gst_rate: float, due_date: str) -> dict:
    settings = get_settings()
    result = await _request(
        "POST", f"{settings.INVOICE_SERVICE_URL.rstrip('/')}/api/v1/invoices/lab/{requirement_id}",
        json={"lab_amount": lab_amount, "gst_rate": gst_rate, "due_date": due_date},
    )
    return result


async def send_invoice(invoice_id: str, to_email: str) -> dict:
    settings = get_settings()
    return await _request(
        "POST", f"{settings.INVOICE_SERVICE_URL.rstrip('/')}/api/v1/invoices/{invoice_id}/send",
        json={"to_email": to_email},
    )
