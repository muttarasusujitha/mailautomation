"""Create an invoice from a purchase order owned by purchase-order-service."""
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.clients.finance import (
    get_invoice_by_purchase_order,
    get_purchase_order,
    upsert_invoice,
)
from app.clients.workflow_context import update_requirement_finance_status
from shared.document_amounts import calculate_document

router = APIRouter()


class InvoiceGenerateRequest(BaseModel):
    invoice_number: Optional[str] = ""
    gst_number: Optional[str] = ""
    invoice_date: Optional[str] = ""
    due_date: Optional[str] = ""
    invoice_type: Optional[str] = ""
    tax_type: Optional[str] = ""
    gst_rate: Optional[float] = None
    additional_notes: Optional[str] = ""
    company_name: Optional[str] = ""
    company_address: Optional[str] = ""
    company_email: Optional[str] = ""
    company_contact: Optional[str] = ""
    company_pan: Optional[str] = ""
    company_gst: Optional[str] = ""
    bank_account_no: Optional[str] = ""
    bank_ifsc: Optional[str] = ""
    place_of_supply: Optional[str] = ""
    signatory_name: Optional[str] = ""


@router.post("/{po_id}/generate-invoice")
async def generate_invoice_from_po(po_id: str, payload: InvoiceGenerateRequest):
    po = await get_purchase_order(po_id)
    if not po:
        raise HTTPException(404, "Purchase order not found")
    if po.get("po_kind") == "trainer" or po_id.startswith("TPO-"):
        raise HTTPException(422, "Generate the invoice from the client PO")

    existing = await get_invoice_by_purchase_order(po_id)
    if existing:
        return {
            "success": True,
            "already_generated": True,
            "invoice_id": existing.get("invoice_id"),
            "invoice": existing,
        }

    invoice_id = f"INV-{uuid.uuid4().hex[:10].upper()}"
    now = datetime.utcnow()
    try:
        totals = calculate_document(
            po.get("items"),
            po.get("total_amount"),
            payload.gst_rate if payload.gst_rate is not None else po.get("gst_rate", 0),
            description=f"{po.get('training_domain') or 'Training'} Training",
            duration=po.get("duration"),
            day_rate=po.get("day_rate"),
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    def issuer_value(key: str) -> str:
        return str(getattr(payload, key, "") or po.get(key) or "").strip()

    company_name = issuer_value("company_name") or "BEULIX SOLUTIONS PRIVATE LIMITED"
    company_gst = issuer_value("company_gst") or str(payload.gst_number or "").strip()
    subtotal = totals["subtotal"]
    gst_rate = totals["gst_rate"]
    grand_total = totals["grand_total"]
    invoice = {
        "invoice_id": invoice_id,
        "invoice_number": payload.invoice_number or invoice_id,
        "po_id": po_id,
        "requirement_id": po.get("requirement_id"),
        "trainer_id": po.get("trainer_id"),
        "vendor_name": po.get("vendor_name"),
        "company_name_short": "BEULIX" if company_name.upper().startswith("BEULIX") else company_name.split()[0],
        "company_name_full": company_name,
        "company_address": issuer_value("company_address"),
        "company_email": issuer_value("company_email"),
        "company_contact": issuer_value("company_contact"),
        "company_pan": issuer_value("company_pan"),
        "company_gst": company_gst,
        "client_name": po.get("client_name"),
        "client_email": po.get("client_email"),
        "client_billing_address": po.get("client_billing_address"),
        "client_address": po.get("client_address") or po.get("client_billing_address"),
        "client_po_number": po.get("client_po_number") or po.get("po_number"),
        "client_po_date": po.get("client_po_date"),
        "client_gstin": po.get("client_gstin"),
        "client_pan": po.get("client_pan"),
        "training_domain": po.get("training_domain"),
        "training_dates": po.get("training_dates"),
        "duration": po.get("duration"),
        "mode": po.get("mode"),
        "day_rate": po.get("day_rate"),
        "total_amount": subtotal,
        "gst_rate": gst_rate,
        "payment_terms": po.get("payment_terms"),
        "terms_and_conditions": po.get("terms_and_conditions", ""),
        "place_of_supply": issuer_value("place_of_supply"),
        "bank_account_no": issuer_value("bank_account_no"),
        "bank_ifsc": issuer_value("bank_ifsc"),
        "signatory_name": issuer_value("signatory_name"),
        "balance_due": grand_total,
        "items": totals["items"],
        "gst_number": company_gst,
        "invoice_date": payload.invoice_date or now.strftime("%d-%m-%Y"),
        "issue_date": payload.invoice_date or now.strftime("%d-%m-%Y"),
        "due_date": payload.due_date or "",
        "invoice_type": payload.invoice_type or "",
        "tax_type": payload.tax_type or "",
        "commercials": {
            "subtotal": subtotal,
            "gst_rate": gst_rate,
            "gst_amount": totals["gst_amount"],
            "grand_total": grand_total,
        },
        "notes": payload.additional_notes,
        "status": "draft",
        "created_at": now,
        "updated_at": now,
    }
    invoice = await upsert_invoice(invoice)
    requirement_id = po.get("requirement_id")
    if requirement_id:
        await update_requirement_finance_status(requirement_id, {
            "invoice_status": "generated",
            "invoice_id": invoice_id,
            "invoice_number": invoice["invoice_number"],
            "client_po_status": "invoice_generated",
        })
    return {"success": True, "invoice_id": invoice_id, "invoice": invoice}
