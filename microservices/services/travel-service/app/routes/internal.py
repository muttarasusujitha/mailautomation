"""Private travel-task APIs used by other domain services."""
import hmac
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel, ConfigDict, Field

from app.config import get_settings
from shared.database.service import get_db

router = APIRouter(prefix="/internal", tags=["travel-internal"])


async def require_internal_token(x_internal_service_token: str = Header(default="")) -> None:
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not hmac.compare_digest(x_internal_service_token, expected):
        raise HTTPException(403, "Internal service authentication required")


class BookingTaskUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fields: dict[str, Any] = Field(min_length=1, max_length=12)


class BookingTaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fields: dict[str, Any] = Field(min_length=10, max_length=32)


class BookingClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str
    offer_id: str


def _allowed_field(name: str) -> bool:
    fixed = {
        "live_flight_search", "live_supplier_raw_offers", "sandbox_hotel_search",
        "sandbox_hotel_raw_offers", "sandbox_booking_status", "updated_at",
        "status", "finance_approved_by", "finance_approval_note", "finance_approved_at",
        "booking_agent_status", "booking_agent_email", "booking_agent_email_id", "booking_agent_error",
        "agent_logistics",
        "booking_reference", "ticket_actual_cost_inr", "hotel_actual_cost_inr", "actual_total_cost_inr",
        "receipt_url", "ticket_or_hotel_document_url", "itinerary_summary", "recorded_by", "recorded_at",
    }
    if name in fixed:
        return True
    parts = name.split(".")
    return (
        len(parts) == 3 and parts[0] == "sandbox_bookings"
        and parts[1] in {"flight", "hotel"}
        and parts[2] in {"status", "offer_id", "started_at", "error", "result", "completed_at"}
    )


@router.post("/booking-tasks", dependencies=[Depends(require_internal_token)])
async def create_booking_task(payload: BookingTaskCreate, db: AsyncIOMotorDatabase = Depends(get_db)):
    allowed = {
        "booking_task_id", "requirement_id", "trainer_id", "trainer_name", "trainer_email",
        "client_name", "client_email", "status", "ticket_required", "hotel_required",
        "preferred_ticket_option", "preferred_hotel_option", "venue_address", "venue_maps_url",
        "training_dates", "trainer_origin", "client_travel_terms", "client_authorization_text",
        "authorization_source", "final_purchase_requires_confirmation", "created_at", "updated_at",
    }
    task = dict(payload.fields)
    if set(task) - allowed:
        raise HTTPException(422, "One or more travel task fields are not accepted")
    for required in ("booking_task_id", "requirement_id", "trainer_id", "status"):
        if not str(task.get(required) or "").strip():
            raise HTTPException(422, f"{required} is required")
    if task["status"] not in {"awaiting_finance_approval", "ready_to_book"}:
        raise HTTPException(422, "New travel tasks must await finance approval or be ready to book")
    active = await db["travel_booking_tasks"].find_one(
        {
            "requirement_id": task["requirement_id"], "trainer_id": task["trainer_id"],
            "status": {"$in": ["awaiting_finance_approval", "ready_to_book"]},
        },
        {"_id": 0},
    )
    if active:
        return {"created": False, "task": active}
    existing = await db["travel_booking_tasks"].find_one({"booking_task_id": task["booking_task_id"]}, {"_id": 0})
    if existing:
        return {"created": False, "task": existing}
    try:
        await db["travel_booking_tasks"].insert_one(task)
    except Exception as exc:
        if getattr(exc, "code", None) != 11000:
            raise
        existing = await db["travel_booking_tasks"].find_one({"booking_task_id": task["booking_task_id"]}, {"_id": 0})
        return {"created": False, "task": existing or {}}
    return {"created": True, "task": task}


@router.get("/booking-tasks", dependencies=[Depends(require_internal_token)])
async def list_booking_tasks(status: str = "", limit: int = 200, db: AsyncIOMotorDatabase = Depends(get_db)):
    query: dict[str, Any] = {}
    statuses = [item.strip() for item in status.split(",") if item.strip()]
    if statuses:
        query["status"] = {"$in": statuses}
    rows = await db["travel_booking_tasks"].find(query, {"_id": 0}).sort("created_at", -1).to_list(max(1, min(limit, 200)))
    return {"tasks": rows}


@router.get("/booking-tasks/{booking_task_id}", dependencies=[Depends(require_internal_token)])
async def get_booking_task(booking_task_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    row = await db["travel_booking_tasks"].find_one({"booking_task_id": booking_task_id}, {"_id": 0})
    if not row:
        raise HTTPException(404, "Travel booking task not found")
    return {"task": row}


@router.patch("/booking-tasks/{booking_task_id}", dependencies=[Depends(require_internal_token)])
async def update_booking_task(booking_task_id: str, payload: BookingTaskUpdate, db: AsyncIOMotorDatabase = Depends(get_db)):
    if any(not _allowed_field(name) for name in payload.fields):
        raise HTTPException(422, "One or more travel task fields are not writable through this API")
    fields = dict(payload.fields)
    fields["updated_at"] = datetime.utcnow()
    result = await db["travel_booking_tasks"].update_one({"booking_task_id": booking_task_id}, {"$set": fields})
    if not result.matched_count:
        raise HTTPException(404, "Travel booking task not found")
    return {"updated": True}


@router.post("/booking-tasks/{booking_task_id}/claim", dependencies=[Depends(require_internal_token)])
async def claim_booking_task(booking_task_id: str, payload: BookingClaim, db: AsyncIOMotorDatabase = Depends(get_db)):
    if payload.category not in {"flight", "hotel"} or not payload.offer_id.strip():
        raise HTTPException(422, "A supported travel category and offer ID are required")
    path = f"sandbox_bookings.{payload.category}"
    now = datetime.utcnow()
    result = await db["travel_booking_tasks"].update_one(
        {"booking_task_id": booking_task_id, f"{path}.status": {"$nin": ["booking_in_progress", "booked"]}},
        {"$set": {f"{path}.status": "booking_in_progress", f"{path}.offer_id": payload.offer_id.strip(), f"{path}.started_at": now, "updated_at": now}},
    )
    if not result.modified_count:
        raise HTTPException(409, "Task is missing or this booking item is already in progress or complete")
    return {"claimed": True}
