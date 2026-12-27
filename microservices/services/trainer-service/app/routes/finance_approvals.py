"""Separate finance approval queue for client PO and invoice requests."""
import base64
import hmac
import logging
import re
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import Response
from fastapi.encoders import jsonable_encoder
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

from app.config import get_settings
from app.clients.auth import get_admin_settings_section
from app.clients.workflow_context import get_generation_mode, get_requirement, find_requirement_by_client_email, update_requirement_finance_status
from app.clients.travel import claim_booking_task, get_booking_task, list_booking_tasks, update_booking_task
from app.clients.email import get_client_message
from app.clients.notification import (
    add_offline_booking_requested_item,
    get_offline_coordination_task,
    update_offline_coordination_task,
)
from app.clients.finance import (
    create_lab_invoice,
    get_invoice,
    get_invoice_by_finance,
    get_purchase_order_by_finance,
    send_invoice,
    update_invoice,
    update_purchase_order,
    upsert_invoice,
    upsert_purchase_order,
)
from app.travel_supplier import (
    TravelLiveBookingDisabled,
    TravelSupplierConfigurationError,
    TravelSupplierError,
    book_amadeus_flight_sandbox,
    book_amadeus_hotel_sandbox,
    list_amadeus_hotels_by_city_sandbox,
    search_amadeus_hotels_sandbox,
    search_amadeus_flights,
    search_amadeus_flights_sandbox,
)
from shared.commercial_policy import commercial_breakdown
from shared.database.service import get_db

router = APIRouter()
settings = get_settings()
logger = logging.getLogger(__name__)


def _restore_approval_timestamps(document: dict) -> dict:
    restored = dict(document)
    for field in ("created_at", "updated_at", "reviewed_at"):
        value = restored.get(field)
        if isinstance(value, str):
            try:
                restored[field] = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                pass
    return restored


def _require_internal_token(token: str | None) -> None:
    expected = settings.INTERNAL_SERVICE_TOKEN
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(401, "Valid internal service token required")


@router.post("/internal/approvals/ensure-trainer-po")
async def internal_ensure_trainer_po_approval(
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Create a trainer PO approval once without overwriting a human decision."""
    _require_internal_token(x_internal_service_token)
    finance_id = str(payload.get("finance_id") or "").strip()
    if not finance_id.startswith("trainer-po:"):
        raise HTTPException(422, "A trainer PO finance ID is required")
    document = payload.get("document")
    if not isinstance(document, dict) or str(document.get("finance_id") or "") != finance_id:
        raise HTTPException(422, "A matching approval document is required")
    document = _restore_approval_timestamps(document)
    await db["finance_approvals"].update_one(
        {"finance_id": finance_id}, {"$setOnInsert": document}, upsert=True,
    )
    row = await db["finance_approvals"].find_one(
        {"finance_id": finance_id}, {"_id": 0, "finance_id": 1, "status": 1},
    ) or {}
    return {"approval": row}


@router.get("/internal/approvals/by-source-email/{source_email_id}")
async def internal_approval_by_source_email(
    source_email_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    row = await db["finance_approvals"].find_one(
        {"source_email_id": source_email_id},
        {"_id": 0, "finance_id": 1, "status": 1, "invoice_id": 1},
    )
    return {"approval": row or {}}


@router.put("/internal/approvals/from-email")
async def internal_upsert_email_finance_approval(
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    fields = payload.get("fields") if isinstance(payload, dict) else None
    if not isinstance(fields, dict):
        raise HTTPException(422, "Approval fields are required")
    allowed = {
        "finance_id", "source_email_id", "client_email", "client_name", "requirement_id", "trainer_id",
        "subject", "request_type", "status", "notification_title", "notification_message", "attachment_names",
        "purchase_order_extraction", "extracted_po_fields", "po_extraction_status", "commercial_breakdown",
        "commercial_split_required", "commercial_split_error", "updated_at",
    }
    if set(fields) - allowed or not fields.get("finance_id") or not fields.get("source_email_id"):
        raise HTTPException(422, "Invalid email finance approval fields")
    fields = _restore_approval_timestamps(fields)
    await db["finance_approvals"].update_one(
        {"source_email_id": fields["source_email_id"]},
        {"$set": fields, "$setOnInsert": {"created_at": fields.get("updated_at")}},
        upsert=True,
    )
    row = await db["finance_approvals"].find_one(
        {"source_email_id": fields["source_email_id"]},
        {"_id": 0, "finance_id": 1, "source_email_id": 1, "status": 1, "invoice_id": 1},
    ) or {}
    return {"approval": row}


@router.patch("/internal/approvals/{finance_id}")
async def internal_patch_finance_approval(
    finance_id: str,
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _require_internal_token(x_internal_service_token)
    fields = payload.get("fields") if isinstance(payload, dict) else None
    allowed = {
        "status", "automation_status", "auto_processing_eligible", "auto_processing_blockers",
        "auto_processing_error", "automation_error", "error", "po_id", "invoice_id", "invoice_status",
        "email_id", "sent_to", "updated_at", "reviewed_at",
    }
    if not isinstance(fields, dict) or not fields or set(fields) - allowed:
        raise HTTPException(422, "Invalid finance approval update fields")
    fields = _restore_approval_timestamps(fields)
    query: dict = {"finance_id": finance_id}
    if payload.get("unless_invoice_sent"):
        query["status"] = {"$ne": "invoice_sent"}
    result = await db["finance_approvals"].update_one(query, {"$set": fields})
    return {"matched": bool(result.matched_count), "modified": bool(result.modified_count)}


class FinanceApproveRequest(BaseModel):
    client_name: str
    client_email: str
    po_number: str
    po_date: str = ""
    total_amount: float
    gst_rate: float = 18.0
    billing_address: str = ""
    gstin: str = ""
    payment_terms: str = ""
    description: str = "Professional services"
    due_date: str = ""


class FinanceRejectRequest(BaseModel):
    reason: str


class LiveFlightQuoteRequest(BaseModel):
    origin_iata: str
    destination_iata: str
    departure_date: str
    return_date: str = ""


class SandboxHotelSearchRequest(BaseModel):
    city_code: str
    check_in_date: str
    check_out_date: str
    adults: int = 1


class SandboxBookingRequest(BaseModel):
    offer_id: str


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _explicit_booking_authorization(value: Any) -> bool:
    text = _clean(value).lower()
    book_words = r"(?:book|arrange|reserve|organise|organize|handle)"
    clahan = r"(?:clahan|clahan technologies)"
    return bool(
        text
        and (
            re.search(rf"{clahan}.{{0,100}}{book_words}", text)
            or re.search(rf"{book_words}.{{0,100}}{clahan}", text)
        )
    )


async def _mark_batch_confirmed_and_pipeline_complete(db, approval: Dict[str, Any]) -> None:
    """A received PO that produced an invoice closes the confirmed batch."""
    requirement_id = _clean(approval.get("requirement_id"))
    trainer_id = _clean(approval.get("trainer_id"))
    try:
        shortlists = db["shortlists"]
    except (KeyError, TypeError, AttributeError):
        shortlists = None
    if not requirement_id:
        client_email = _clean(approval.get("client_email"))
        if client_email:
            requirement = await find_requirement_by_client_email(client_email)
            if requirement:
                requirement_id = _clean(requirement.get("requirement_id"))
                trainer_id = trainer_id or _clean(requirement.get("selected_trainer_id"))
    if not requirement_id:
        return
    now = datetime.utcnow()
    await update_requirement_finance_status(requirement_id, {
            "batch_confirmed": True,
            "client_po_received": True,
            "invoice_sent": True,
            "status": "completed",
            "pipeline_status": "completed",
    })
    summary = {
        "pipeline_summary.status": "completed",
        "pipeline_summary.current_stage": "training_confirmed",
        "pipeline_summary.batch_confirmed": True,
        "updated_at": now,
    }
    if shortlists is None:
        return
    if not trainer_id:
        shortlist = await shortlists.find_one(
            {"requirement_id": requirement_id},
            {"_id": 0, "selected_trainer_id": 1, "top_trainers": 1},
        ) or {}
        trainer_id = _clean(shortlist.get("selected_trainer_id"))
        if not trainer_id:
            for trainer in shortlist.get("top_trainers") or []:
                if trainer.get("selected") or _clean(trainer.get("selection_status")) == "selected":
                    trainer_id = _clean(trainer.get("trainer_id"))
                    break
    if trainer_id:
        await shortlists.update_one(
            {"requirement_id": requirement_id, "top_trainers.trainer_id": trainer_id},
            {"$set": {
                **summary,
                "top_trainers.$.pipeline_status": "training_confirmed",
                "top_trainers.$.batch_confirmed": True,
                "top_trainers.$.client_po_received": True,
                "top_trainers.$.invoice_sent": True,
            }},
        )
    else:
        await shortlists.update_one({"requirement_id": requirement_id}, {"$set": summary})


@router.get("/approvals")
async def list_finance_approvals(db: AsyncIOMotorDatabase = Depends(get_db)):
    rows = await db["finance_approvals"].find({}, {"_id": 0}).sort("created_at", -1).to_list(200)
    travel_booking_tasks = await list_booking_tasks(
        statuses=["awaiting_finance_approval", "ready_to_book", "booked_pending_cost_review"], limit=100,
    )
    for task in travel_booking_tasks:
        rows.append({
            **task,
            "finance_id": task.get("booking_task_id"),
            "request_type": "travel_booking",
            "status": "pending_human_approval" if task.get("status") == "awaiting_finance_approval" else task.get("status"),
        })
    return {"approvals": rows, "pending": sum(1 for row in rows if row.get("status") == "pending_human_approval")}


@router.get("/travel-bookings")
async def list_travel_bookings(db: AsyncIOMotorDatabase = Depends(get_db)):
    tasks = await list_booking_tasks(limit=200)
    bookings = []
    for task in tasks:
        requirement = await get_requirement(_clean(task.get("requirement_id")))
        bookings.append({
            **task,
            "client_name": _clean(requirement.get("client_name") or requirement.get("client_company")),
            "live_supplier_search": bool(task.get("live_flight_search")),
        })
    return {"bookings": bookings}


@router.post("/travel-bookings/{booking_task_id}/live-flight-quotes")
async def live_flight_quotes(
    booking_task_id: str,
    payload: LiveFlightQuoteRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    task = await get_booking_task(booking_task_id)
    if not task:
        raise HTTPException(404, "Travel booking task not found")
    if not task.get("ticket_required"):
        raise HTTPException(409, "This booking does not require a flight")
    raw_quotes = await search_amadeus_flights(
        origin_iata=payload.origin_iata.strip().upper(),
        destination_iata=payload.destination_iata.strip().upper(),
        departure_date=payload.departure_date.strip(),
        return_date=payload.return_date.strip(),
    )
    quotes = [{key: value for key, value in quote.items() if key != "raw_offer"} for quote in raw_quotes]
    await update_booking_task(booking_task_id, {
            "live_flight_search": {
                "origin_iata": payload.origin_iata.strip().upper(),
                "destination_iata": payload.destination_iata.strip().upper(),
                "departure_date": payload.departure_date.strip(),
                "quotes": quotes,
                "searched_at": datetime.utcnow(),
            },
            "live_supplier_raw_offers": [quote.get("raw_offer") for quote in raw_quotes if quote.get("raw_offer")],
            "updated_at": datetime.utcnow(),
        })
    return {"success": True, "booking_task_id": booking_task_id, "quotes": quotes}


@router.post("/travel-bookings/{booking_task_id}/sandbox/flight-quotes")
async def sandbox_flight_quotes(
    booking_task_id: str,
    payload: LiveFlightQuoteRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    task = await _authorized_sandbox_task(db, booking_task_id, "flight")
    try:
        raw_quotes = await search_amadeus_flights_sandbox(
            origin_iata=payload.origin_iata.strip().upper(),
            destination_iata=payload.destination_iata.strip().upper(),
            departure_date=payload.departure_date.strip(),
            return_date=payload.return_date.strip(),
        )
    except TravelLiveBookingDisabled as exc:
        raise HTTPException(403, str(exc)) from exc
    except TravelSupplierConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except TravelSupplierError as exc:
        raise HTTPException(502, str(exc)) from exc
    quotes = [{key: value for key, value in quote.items() if key != "raw_offer"} for quote in raw_quotes]
    await update_booking_task(booking_task_id, {
            "live_flight_search": {
                "supplier": "amadeus_sandbox",
                "origin_iata": payload.origin_iata.strip().upper(),
                "destination_iata": payload.destination_iata.strip().upper(),
                "departure_date": payload.departure_date.strip(),
                "return_date": payload.return_date.strip(),
                "quotes": quotes,
                "searched_at": datetime.utcnow(),
            },
            "live_supplier_raw_offers": [quote.get("raw_offer") for quote in raw_quotes if quote.get("raw_offer")],
            "updated_at": datetime.utcnow(),
        })
    return {"success": True, "booking_task_id": booking_task_id, "quotes": quotes, "sandbox": True}


def _sandbox_traveler() -> Dict[str, Any]:
    """Synthetic identity only; Amadeus explicitly warns against real PII in test."""
    return {
        "id": "1",
        "dateOfBirth": "1990-01-01",
        "name": {"firstName": "TEST", "lastName": "TRAVELER"},
        "gender": "MALE",
        "contact": {
            "emailAddress": "sandbox-traveler@example.com",
            "phones": [{"deviceType": "MOBILE", "countryCallingCode": "1", "number": "2025550100"}],
        },
    }


def _sandbox_guest(index: int = 1) -> Dict[str, str]:
    return {
        "title": "MR", "first_name": "TEST", "last_name": f"GUEST{index}",
        "phone": "+12025550100", "email": f"sandbox-guest-{index}@example.com",
    }


async def _authorized_sandbox_task(db, booking_task_id: str, category: str) -> Dict[str, Any]:
    task = await get_booking_task(booking_task_id)
    if not task:
        raise HTTPException(404, "Travel booking task not found")
    if (
        not _explicit_booking_authorization(task.get("client_authorization_text"))
        or not _explicit_booking_authorization(task.get("client_travel_terms"))
        or not task.get("authorization_source")
    ):
        raise HTTPException(409, "Verified client authorization is required before sandbox booking.")
    if _clean(task.get("status")).lower() not in {"awaiting_finance_approval", "ready_to_book"}:
        raise HTTPException(409, "Sandbox bookings are only available for open, client-authorized travel tasks.")
    if category == "flight" and not task.get("ticket_required"):
        raise HTTPException(409, "This booking does not require a flight.")
    if category == "hotel" and not task.get("hotel_required"):
        raise HTTPException(409, "This booking does not require a hotel.")
    return task


@router.post("/travel-bookings/{booking_task_id}/sandbox/hotel-quotes")
async def sandbox_hotel_quotes(
    booking_task_id: str,
    payload: SandboxHotelSearchRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    task = await _authorized_sandbox_task(db, booking_task_id, "hotel")
    try:
        hotels = await list_amadeus_hotels_by_city_sandbox(city_code=payload.city_code)
        hotel_ids = [row["hotel_id"] for row in hotels]
        if not hotel_ids:
            return {"success": True, "booking_task_id": booking_task_id, "quotes": [], "sandbox": True}
        raw_quotes = await search_amadeus_hotels_sandbox(
            hotel_ids=hotel_ids,
            check_in_date=payload.check_in_date,
            check_out_date=payload.check_out_date,
            adults=payload.adults,
        )
    except TravelLiveBookingDisabled as exc:
        raise HTTPException(403, str(exc)) from exc
    except TravelSupplierConfigurationError as exc:
        raise HTTPException(503, str(exc)) from exc
    except TravelSupplierError as exc:
        raise HTTPException(502, str(exc)) from exc
    quotes = [{key: value for key, value in quote.items() if key != "raw_offer"} for quote in raw_quotes]
    await update_booking_task(booking_task_id, {
            "sandbox_hotel_search": {
                "city_code": payload.city_code.strip().upper(),
                "check_in_date": payload.check_in_date,
                "check_out_date": payload.check_out_date,
                "adults": max(1, min(int(payload.adults), 9)),
                "quotes": quotes,
                "searched_at": datetime.utcnow(),
            },
            "sandbox_hotel_raw_offers": [quote["raw_offer"] for quote in raw_quotes],
            "updated_at": datetime.utcnow(),
        })
    return {"success": True, "booking_task_id": booking_task_id, "quotes": quotes, "sandbox": True}


@router.post("/travel-bookings/{booking_task_id}/sandbox/{category}/book")
async def sandbox_book_travel_item(
    booking_task_id: str,
    category: str,
    payload: SandboxBookingRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if category not in {"flight", "hotel"}:
        raise HTTPException(404, "Sandbox booking supports flight and hotel items only.")
    task = await _authorized_sandbox_task(db, booking_task_id, category)
    if category == "flight":
        raw_offers = task.get("live_supplier_raw_offers") or []
        offer = next((row for row in raw_offers if _clean(row.get("id")) == payload.offer_id), None)
    else:
        raw_offers = task.get("sandbox_hotel_raw_offers") or []
        offer = next((row for row in raw_offers if _clean(row.get("id")) == payload.offer_id), None)
    if not offer:
        raise HTTPException(404, "Selected supplier offer was not found. Refresh the quote before booking.")

    booking_path = f"sandbox_bookings.{category}"
    await claim_booking_task(booking_task_id, category=category, offer_id=payload.offer_id)

    try:
        result = (
            await book_amadeus_flight_sandbox(offer=offer, traveler=_sandbox_traveler())
            if category == "flight"
            else await book_amadeus_hotel_sandbox(
                offer_id=payload.offer_id,
                guests=[_sandbox_guest(index) for index in range(1, max(1, min(int((task.get("sandbox_hotel_search") or {}).get("adults") or 1), 9)) + 1)],
            )
        )
        if not result.get("supplier_order_id"):
            raise TravelSupplierError("Amadeus returned no sandbox booking reference.")
    except TravelLiveBookingDisabled as exc:
        await update_booking_task(booking_task_id, {f"{booking_path}.status": "blocked_live_purchase", f"{booking_path}.error": str(exc)})
        raise HTTPException(403, str(exc)) from exc
    except (TravelSupplierConfigurationError, TravelSupplierError) as exc:
        await update_booking_task(booking_task_id, {f"{booking_path}.status": "failed", f"{booking_path}.error": str(exc)})
        raise HTTPException(502, str(exc)) from exc

    await update_booking_task(booking_task_id, {
            f"{booking_path}.status": "booked",
            f"{booking_path}.result": result,
            f"{booking_path}.completed_at": datetime.utcnow(),
            "updated_at": datetime.utcnow(),
        })
    booked_items = {**(task.get("sandbox_bookings") or {}), category: {"status": "booked"}}
    required_items = [
        item for item, required in (("flight", task.get("ticket_required")), ("hotel", task.get("hotel_required")))
        if required
    ]
    all_booked = all((booked_items.get(item) or {}).get("status") == "booked" for item in required_items)
    await update_booking_task(booking_task_id, {"sandbox_booking_status": "sandbox_booking_complete" if all_booked else "sandbox_booking_partial"})
    return {
        "success": True,
        "booking_task_id": booking_task_id,
        "category": category,
        "booking": result,
        "sandbox_booking_status": "sandbox_booking_complete" if all_booked else "sandbox_booking_partial",
        "sandbox": True,
    }


@router.get("/approvals/{finance_id}/source-document")
async def get_approval_source_document(finance_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    approval = await db["finance_approvals"].find_one(
        {"finance_id": finance_id}, {"_id": 0, "source_email_id": 1, "attachment_names": 1},
    )
    if not approval:
        raise HTTPException(404, "Finance approval not found")
    source = await get_client_message(str(approval.get("source_email_id") or ""), include_attachments=True) if approval.get("source_email_id") else {}
    for attachment in source.get("attachments") or []:
        filename = str(attachment.get("filename") or "purchase-order.pdf")
        encoded = attachment.get("content_base64") or ""
        if filename.lower().endswith(".pdf") and encoded:
            try:
                content = base64.b64decode(encoded, validate=True)
            except Exception:
                continue
            safe_filename = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "purchase-order.pdf"
            return Response(
                content=content,
                media_type="application/pdf",
                headers={"Content-Disposition": f'inline; filename="{safe_filename}"'},
            )
    raise HTTPException(404, "No captured PDF is available on the source email")


@router.post("/approvals/{finance_id}/reject")
async def reject_finance_approval(finance_id: str, payload: FinanceRejectRequest, db: AsyncIOMotorDatabase = Depends(get_db)):
    result = await db["finance_approvals"].update_one(
        {"finance_id": finance_id, "status": "pending_human_approval"},
        {"$set": {"status": "rejected", "rejection_reason": payload.reason, "reviewed_at": datetime.utcnow(), "updated_at": datetime.utcnow()}},
    )
    if not result.modified_count:
        raise HTTPException(404, "Pending finance approval not found")
    return {"success": True, "finance_id": finance_id, "status": "rejected"}


@router.post("/approvals/{finance_id}/approve-trainer-po")
async def approve_and_send_trainer_po(finance_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    processable_statuses = ["pending_human_approval", "trainer_po_send_failed"]
    approval = await db["finance_approvals"].find_one({"finance_id": finance_id, "request_type": "trainer_po", "status": {"$in": processable_statuses}}, {"_id": 0})
    if not approval:
        raise HTTPException(404, "Pending trainer PO approval not found")
    requirement = await get_requirement(_clean(approval.get("requirement_id")))
    commercials = commercial_breakdown(requirement)
    if commercials["needs_lab_price"] or commercials["invalid"]:
        raise HTTPException(409, "The training and lab commercial split must be completed before sending the trainer PO")
    # Recalculate at send time so a lab workbook received after trainer
    # selection cannot leave the trainer PO based on the combined budget.
    trainer_amount = commercials["trainer_amount"]
    if trainer_amount <= 0:
        raise HTTPException(400, "Training commercial amount is required before sending the trainer PO")
    claimed = await db["finance_approvals"].update_one(
        {"finance_id": finance_id, "request_type": "trainer_po", "status": {"$in": processable_statuses}},
        {"$set": {"status": "sending_trainer_po", "updated_at": datetime.utcnow()}},
    )
    if not claimed.modified_count:
        raise HTTPException(409, "Trainer PO is already being processed")
    po_id = f"TPO-{uuid.uuid5(uuid.NAMESPACE_URL, finance_id).hex[:10].upper()}"
    now = datetime.utcnow()
    po = {
        "po_kind": "trainer", "po_id": po_id, "po_number": approval.get("po_number") or po_id,
        "requirement_id": approval.get("requirement_id"), "trainer_id": approval.get("trainer_id"),
        "vendor_name": approval.get("trainer_name"), "vendor_email": approval.get("trainer_email"),
        "client_name": approval.get("client_name"), "client_email": approval.get("client_email"),
        "training_domain": approval.get("training_domain"), "training_dates": approval.get("training_dates"),
        "company_name": "BEULIX SOLUTIONS PRIVATE LIMITED",
        "total_amount": trainer_amount, "gst_rate": 0,
        "commercial_breakdown": commercials,
        "items": [{"description": f"Training services for {approval.get('requirement_id')}", "quantity": 1, "rate": trainer_amount, "amount": trainer_amount}],
        "status": "draft", "created_at": now, "updated_at": now,
    }
    await upsert_purchase_order(po)
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            pdf = await client.post(f"{settings.DOCUMENT_SERVICE_URL.rstrip('/')}/api/v1/documents/pdf/purchase-order", json=jsonable_encoder(po))
            pdf.raise_for_status()
            if not pdf.content:
                raise ValueError("Trainer PO PDF is empty")
            sent = await client.post(f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/email/send", json=jsonable_encoder({
                "to": approval.get("trainer_email"), "subject": f"Purchase Order {po['po_number']} - Beulix Solutions Private Limited",
                "body": f"Hello {approval.get('trainer_name') or 'Trainer'},\n\nPlease find the approved purchase order attached.\n\nRegards,\nBeulix Solutions Private Limited",
                "mail_type": "trainer_purchase_order", "idempotency_key": f"trainer-po:{finance_id}",
                "attachments": [{"filename": f"{po_id}.pdf", "content_base64": base64.b64encode(pdf.content).decode(), "subtype": "pdf"}],
            }))
            sent.raise_for_status()
            if sent.json().get("success") is not True:
                raise ValueError("Trainer PO email delivery is not confirmed")
    except Exception as exc:
        await db["finance_approvals"].update_one({"finance_id": finance_id}, {"$set": {"status": "trainer_po_send_failed", "error": str(exc), "updated_at": datetime.utcnow()}})
        raise HTTPException(502, f"Trainer PO created but could not be sent: {exc}")
    await update_purchase_order(po_id, {"status": "sent", "sent_to": approval.get("trainer_email"), "sent_at": datetime.utcnow()})
    await db["finance_approvals"].update_one({"finance_id": finance_id}, {"$set": {"status": "trainer_po_sent", "po_id": po_id, "total_amount": trainer_amount, "commercial_breakdown": commercials, "reviewed_at": datetime.utcnow(), "updated_at": datetime.utcnow()}})
    await update_requirement_finance_status(_clean(approval.get("requirement_id")), {
        "trainer_po_approval_status": "sent", "trainer_po_id": po_id,
    })
    requirement_id = _clean(approval.get("requirement_id"))
    trainer_id = _clean(approval.get("trainer_id"))
    task = await update_offline_coordination_task(requirement_id, trainer_id, {
        "status": "pending_completion", "trainer_po_id": po_id,
        "trainer_po_sent_at": datetime.utcnow(), "updated_at": datetime.utcnow(),
    })
    if task.get("whatsapp_group_requested"):
        try:
            async with httpx.AsyncClient(timeout=35) as client:
                group = await client.post(
                    f"{settings.NOTIFICATION_SERVICE_URL.rstrip('/')}/api/v1/notifications/whatsapp/groups/offline/{approval.get('requirement_id')}"
                )
            group.raise_for_status()
            group_result = group.json()
            await update_offline_coordination_task(requirement_id, trainer_id, {
                "whatsapp_group_creation_result": group_result, "updated_at": datetime.utcnow(),
            })
        except Exception as exc:
            await update_offline_coordination_task(requirement_id, trainer_id, {
                "whatsapp_group_status": "staff_action_required", "whatsapp_group_error": str(exc)[:500],
                "updated_at": datetime.utcnow(),
            })
    if task:
        await dispatch_offline_bookings(approval["requirement_id"], db)
    return {"success": True, "status": "trainer_po_sent", "po_id": po_id, "sent_to": approval.get("trainer_email")}


@router.post("/offline-coordination/{requirement_id}/booking-request")
async def dispatch_offline_bookings(requirement_id: str, db=Depends(get_db)):
    requirement = await get_requirement(requirement_id)
    trainer_id = requirement.get("selected_trainer_id")
    task = await get_offline_coordination_task(requirement_id, trainer_id)
    if not task or requirement.get("trainer_po_approval_status") != "sent":
        return {"status": "awaiting_trainer_po"}
    logistics = requirement.get("offline_logistics") or {}
    owners = logistics.get("owners") or {}
    answers = logistics.get("answers") or {}
    requested_categories = [key for key in ("travel", "accommodation", "food") if owners.get(key) == "clahan"]
    blocked_live_categories = [key for key in requested_categories if key in {"travel", "accommodation"}]
    categories = [key for key in requested_categories if key == "food"]
    if not requested_categories:
        return {"status": "no_clahan_bookings"}
    offline_operations = await get_admin_settings_section("offlineOperations")
    agent_email = str(offline_operations.get("travelAgentEmail") or "").strip()
    update = {
        "logistics_owners": owners,
        "blocked_live_booking_categories": blocked_live_categories,
        "updated_at": datetime.utcnow(),
    }
    sent_items = set(task.get("booking_requested_items") or [])
    if task.get("booking_request_status") == "sent" and "booking_requested_items" not in task:
        sent_items.update(k for k,v in (task.get("logistics_owners") or {}).items() if v == "clahan")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            for category in categories:
                if category in sent_items:
                    continue
                if not agent_email:
                    raise ValueError("Set the travel agent email in Offline Operations")
                body = (
                    f"Please arrange {category} for {task.get('trainer_name') or 'the selected trainer'}.\n"
                    f"Trainer contact: {task.get('trainer_email') or 'Please confirm'}\n"
                    f"Training: {requirement.get('technology_needed') or requirement_id}\n"
                    f"Dates: {requirement.get('training_dates') or requirement.get('timeline_start') or 'Please confirm'}\n"
                    f"Venue: {logistics.get('venue') or requirement.get('location') or 'Please confirm'}\n"
                    f"Client instructions: {answers.get(category) or 'Please confirm details'}\n"
                    f"Approved limit: {(logistics.get('limits') or {}).get(category) or 'Refer to client instructions'}\n\n"
                    "Confirm missing traveler details, dates and limits before purchase. Please share the itinerary "
                    "and tickets with the trainer, and return the booking reference, actual expense and receipts to Clahan."
                )
                response = await client.post(f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/email/send", json={
                    "to": agent_email, "subject": f"Offline {category} booking request - {requirement_id}",
                    "body": body, "mail_type": "offline_booking_request", "requirement_id": requirement_id,
                    "trainer_id": trainer_id, "idempotency_key": f"offline-booking:{requirement_id}:{trainer_id}:{category}",
                })
                response.raise_for_status()
                if response.json().get("success") is not True:
                    raise ValueError("Travel agent email delivery is not confirmed")
                task = await add_offline_booking_requested_item(requirement_id, trainer_id, category)
        update.update(booking_request_status="sent", travel_agent_email=agent_email, booking_request_error="")
    except (ValueError, httpx.HTTPError) as exc:
        update.update(booking_request_status="failed", booking_request_error=str(exc)[:500])
    if not categories:
        update.update(booking_request_status="sandbox_only", booking_request_error="Live travel/accommodation dispatch is blocked; use the authorized Amadeus sandbox booking flow.")
    await update_offline_coordination_task(requirement_id, trainer_id, update)
    return {
        "status": update["booking_request_status"],
        "blocked_live_categories": blocked_live_categories,
        "error": update.get("booking_request_error", ""),
    }


async def _send_lab_invoice_for_po(db, finance_id: str, approval: Dict[str, Any], payload: FinanceApproveRequest) -> Dict[str, Any]:
    """Create and send the separate lab invoice of a combined client PO.

    The training invoice is already sent when this runs, so every failure is
    recorded on the finance item and never undoes the training invoice.
    """
    requirement_id = _clean(approval.get("requirement_id"))
    commercials = approval.get("commercial_breakdown") or {}
    if not commercials and requirement_id:
        requirement = await get_requirement(requirement_id)
        commercials = commercial_breakdown(requirement) if requirement else {}
    lab_amount = float(commercials.get("lab_client_amount") or 0)
    if lab_amount <= 0:
        return {"lab_invoice_status": "not_applicable"}
    training_amount = float(commercials.get("training_client_amount") or 0)
    lab_invoice_id = ""
    if not requirement_id:
        # Lab invoices are keyed by requirement_id (the lab_cost_requests key).
        result = {"lab_invoice_status": "blocked", "lab_invoice_error": "Finance item has no requirement_id; the lab invoice cannot be linked to its lab-cost request"}
    elif training_amount and payload.total_amount > training_amount + 0.01:
        result = {"lab_invoice_status": "review_required", "lab_invoice_error": f"Training invoice amount {payload.total_amount:.2f} exceeds the training share {training_amount:.2f}; lab invoice not created to avoid billing the lab twice"}
    else:
        try:
            created = await create_lab_invoice(
                requirement_id, lab_amount=lab_amount, gst_rate=payload.gst_rate, due_date=payload.due_date,
            )
            lab_invoice = created["invoice"]
            lab_invoice_id = lab_invoice["invoice_id"]
            if _clean(lab_invoice.get("status")).lower() != "sent":
                # Bill the lab share against the same PO and billing details as the training invoice.
                await update_invoice(lab_invoice_id, {
                    "client_name": payload.client_name, "client_email": payload.client_email,
                    "client_billing_address": payload.billing_address, "client_address": payload.billing_address,
                    "client_po_number": payload.po_number, "client_po_date": payload.po_date,
                    "client_gstin": payload.gstin, "payment_terms": payload.payment_terms,
                    "source_finance_id": finance_id, "trainer_id": _clean(approval.get("trainer_id")),
                })
            await send_invoice(lab_invoice_id, payload.client_email)
            result = {"lab_invoice_status": "sent", "lab_invoice_id": lab_invoice_id, "lab_invoice_error": ""}
        except Exception as exc:
            logger.exception("Automatic lab invoice failed for finance item %s", finance_id)
            detail = exc.detail if isinstance(exc, HTTPException) else str(exc)
            result = {"lab_invoice_status": "failed", "lab_invoice_id": lab_invoice_id, "lab_invoice_error": str(detail)[:500]}
    await db["finance_approvals"].update_one({"finance_id": finance_id}, {"$set": {**result, "updated_at": datetime.utcnow()}})
    if requirement_id:
        await update_requirement_finance_status(requirement_id, {
            "lab_invoice_status": result["lab_invoice_status"], "lab_invoice_id": result.get("lab_invoice_id", ""), "updated_at": datetime.utcnow(),
        })
    return result


# Finance items whose client invoice may be (re)sent. approved_invoice_send_failed
# is retryable because the retry reuses the same invoice and idempotency key.
INVOICE_SENDABLE_STATUSES = ("pending_human_approval", "automation_blocked", "automation_failed", "approved_invoice_send_failed")


def _invoice_terms_changed(invoice: Dict[str, Any], payload: "FinanceApproveRequest") -> bool:
    """True when a retry bills different figures than the stored invoice.

    A draft that was never priced (email-service saves drafts with the PO's
    figures) counts as changed only if it carries an amount.
    """
    def money(value):
        try:
            return round(float(value), 2)
        except (TypeError, ValueError):
            return None
    stored_amount = money(invoice.get("total_amount"))
    if stored_amount is None:
        return False
    if not invoice.get("send_attempted_at") and _clean(invoice.get("status")).lower() != "sent":
        # Never emailed: the retry simply reprices the same draft.
        return False
    return stored_amount != money(payload.total_amount) or money(invoice.get("gst_rate")) != money(payload.gst_rate)


async def _finance_document_ids(db, finance_id: str, approval: Dict[str, Any]):
    """PO and invoice IDs already tied to this finance item, or new ones for a first send."""
    po_id = _clean(approval.get("po_id"))
    invoice_id = _clean(approval.get("invoice_id"))
    if not invoice_id:
        # The training invoice only; the PO's lab invoice has invoice_kind "lab".
        existing = await get_invoice_by_finance(finance_id)
        invoice_id = _clean(existing.get("invoice_id"))
        po_id = po_id or _clean(existing.get("po_id"))
    if not po_id:
        existing_po = await get_purchase_order_by_finance(finance_id)
        po_id = _clean(existing_po.get("po_id"))
    return (po_id or f"PO-{uuid.uuid4().hex[:10].upper()}", invoice_id or f"INV-{uuid.uuid4().hex[:10].upper()}")


@router.post("/approvals/{finance_id}/approve-send")
async def approve_and_send_invoice(finance_id: str, payload: FinanceApproveRequest, db: AsyncIOMotorDatabase = Depends(get_db)):
    if payload.total_amount <= 0:
        raise HTTPException(400, "Approved PO amount must be greater than zero")
    # Atomically claim the approval before creating documents or sending mail.
    # A duplicate click can therefore never create two invoices. Items whose
    # automatic processing was blocked or failed are released here as well.
    claimed = await db["finance_approvals"].update_one(
        {"finance_id": finance_id, "request_type": {"$ne": "trainer_po"}, "status": {"$in": list(INVOICE_SENDABLE_STATUSES)}},
        {"$set": {"status": "processing_invoice", "updated_at": datetime.utcnow()}},
    )
    if not claimed.modified_count:
        raise HTTPException(404, "Pending finance approval not found")
    approval = await db["finance_approvals"].find_one({"finance_id": finance_id}, {"_id": 0}) or {}
    now = datetime.utcnow()
    # A retry reuses this finance item's PO and invoice numbers. The email
    # idempotency key below is built from the invoice ID, so an invoice that was
    # delivered before a timeout is reported as already sent, never sent twice.
    po_id, invoice_id = await _finance_document_ids(db, finance_id, approval)
    # Changed amounts are a corrected invoice: it gets a new number (and so a new
    # idempotency key) and is emailed. The previous invoice, which may already
    # have reached the client, is kept and marked superseded, so the records
    # never show figures the client did not receive.
    previous_invoice = await get_invoice(invoice_id)
    if previous_invoice and _invoice_terms_changed(previous_invoice, payload):
        superseded_id = invoice_id
        invoice_id = f"INV-{uuid.uuid4().hex[:10].upper()}"
        await update_invoice(superseded_id, {
            "status": "superseded", "superseded_by": invoice_id, "updated_at": now,
        })
    item = {"description": payload.description, "quantity": 1, "rate": payload.total_amount, "amount": payload.total_amount}
    gst_amount = round(payload.total_amount * payload.gst_rate / 100, 2)
    grand_total = round(payload.total_amount + gst_amount, 2)
    linked_requirement_id = _clean(approval.get("requirement_id"))
    linked_trainer_id = _clean(approval.get("trainer_id"))
    po = {"po_id": po_id, "po_number": payload.po_number, "client_po_number": payload.po_number, "client_po_date": payload.po_date, "client_name": payload.client_name, "client_email": payload.client_email, "client_billing_address": payload.billing_address, "client_gstin": payload.gstin, "total_amount": payload.total_amount, "gst_rate": payload.gst_rate, "payment_terms": payload.payment_terms, "items": [item], "status": "approved", "source_finance_id": finance_id, "requirement_id": linked_requirement_id, "trainer_id": linked_trainer_id, "created_at": now, "updated_at": now}
    invoice = {"invoice_id": invoice_id, "invoice_number": invoice_id, "po_id": po_id, "client_name": payload.client_name, "client_email": payload.client_email, "client_billing_address": payload.billing_address, "client_address": payload.billing_address, "client_po_number": payload.po_number, "client_po_date": payload.po_date, "client_gstin": payload.gstin, "total_amount": payload.total_amount, "gst_rate": payload.gst_rate, "payment_terms": payload.payment_terms, "items": [item], "invoice_date": now.strftime("%d-%m-%Y"), "issue_date": now.strftime("%d-%m-%Y"), "due_date": payload.due_date, "commercials": {"subtotal": payload.total_amount, "gst_rate": payload.gst_rate, "gst_amount": gst_amount, "grand_total": grand_total}, "balance_due": grand_total, "status": "draft", "source_finance_id": finance_id, "requirement_id": linked_requirement_id, "trainer_id": linked_trainer_id, "created_at": now, "updated_at": now}
    # One PO and one invoice document per finance item, including the draft
    # email-service saved for it and any earlier attempt.
    po_created = po.pop("created_at")
    invoice_created = invoice.pop("created_at")
    # Keyed by ID: the lab invoice of the same PO also carries source_finance_id.
    po["created_at"] = po_created
    invoice["created_at"] = invoice_created
    await upsert_purchase_order(po)
    await upsert_invoice(invoice)
    doc_url, email_url = settings.DOCUMENT_SERVICE_URL.rstrip("/"), settings.EMAIL_SERVICE_URL.rstrip("/")
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            # Generate distinct documents in one approved finance action. A lab
            # commercial is never added to the trainer PO or training invoice.
            attachments = []
            for document in [invoice]:
                invoice_document = {**document, "created_at": now}
                pdf = await client.post(f"{doc_url}/api/v1/documents/pdf/invoice", json=jsonable_encoder({key: value for key, value in invoice_document.items() if key != "_id"}))
                pdf.raise_for_status()
                if not pdf.content:
                    raise ValueError("Invoice PDF is empty")
                attachments.append({"filename": f"{document['invoice_id']}.pdf", "content_base64": base64.b64encode(pdf.content).decode(), "subtype": "pdf"})
            finance_name = str(payload.client_name or "").strip()
            finance_greeting = f"Hello {finance_name}," if finance_name and finance_name.lower() not in {"client", "team"} else "Hello,"
            invoice_label = "invoice"
            finance_body = (
                f"{finance_greeting}\n\n"
                f"Please find the {invoice_label} attached against PO {payload.po_number}.\n\n"
                "Thanks and Regards,\nMurali Mohan M\nBeulix Solutions Private Limited"
            )
            # From here the client may receive this invoice even if the reply is
            # lost, so a retry with different figures must use a new invoice.
            await update_invoice(invoice_id, {"send_attempted_at": datetime.utcnow()})
            mail = await client.post(f"{email_url}/api/v1/email/send", json={
                "to": payload.client_email,
                "subject": f"Invoice {invoice_id} - Clahan Technologies",
                "body": finance_body,
                "mail_type": "finance_invoice",
                "idempotency_key": f"finance-invoice:{invoice_id}:{payload.client_email.strip().lower()}",
                "attachments": [{"filename": f"{invoice_id}.pdf", "content_base64": base64.b64encode(pdf.content).decode(), "subtype": "pdf"}],
                "ai_generate": await get_generation_mode() == "ai",
                "ai_context": {
                    "workflow": "invoice",
                    "requirement_id": linked_requirement_id,
                    "invoice_number": invoice_id,
                    "client_name": payload.client_name,
                    "po_number": payload.po_number,
                    "commercial": grand_total,
                    "requested_action": "review the attached invoice",
                },
            })
            mail.raise_for_status()
            if mail.json().get("success") is not True:
                raise HTTPException(502, "Invoice email delivery is not confirmed")
    except Exception as exc:
        await db["finance_approvals"].update_one({"finance_id": finance_id}, {"$set": {"status": "approved_invoice_send_failed", "error": str(exc), "po_id": po_id, "invoice_id": invoice_id, "updated_at": datetime.utcnow()}})
        raise HTTPException(502, f"Invoice created but email failed: {exc}")
    email_id = _clean((mail.json() or {}).get("email_id"))
    await update_invoice(invoice_id, {"status": "sent", "sent_to": payload.client_email, "email_id": email_id, "sent_at": datetime.utcnow()})
    await db["finance_approvals"].update_one({"finance_id": finance_id}, {"$set": {"status": "invoice_sent", "po_id": po_id, "invoice_id": invoice_id, "email_id": email_id, "sent_to": payload.client_email, "reviewed_at": datetime.utcnow(), "updated_at": datetime.utcnow()}})
    try:
        lab_result = await _send_lab_invoice_for_po(db, finance_id, approval, payload)
    except Exception as exc:
        logger.exception("Lab invoice status could not be recorded for finance item %s", finance_id)
        lab_result = {"lab_invoice_status": "failed", "lab_invoice_error": str(exc)[:500]}
    await _mark_batch_confirmed_and_pipeline_complete(db, approval)
    return {"success": True, "finance_id": finance_id, "po_id": po_id, "invoice_id": invoice_id, "email_id": email_id, "sent_to": payload.client_email, "status": "invoice_sent", "batch_confirmed": True, "pipeline_status": "completed", **lab_result}
