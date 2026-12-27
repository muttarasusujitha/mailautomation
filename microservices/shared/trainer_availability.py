"""Shared company and schedule helpers for independent client requirements."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime, timedelta
from uuid import uuid4

from pymongo.errors import DuplicateKeyError
from pymongo import ReturnDocument


ACTIVE_BOOKING_STAGES = {
    "selected",
    "toc_requested",
    "toc_received_pending",
    "training_confirmed",
    "po_requested",
    "client_po_received",
    "invoice_generated",
    "invoice_draft_sent_for_review",
    "invoice_sent",
}
TERMINAL_REQUIREMENT_STATES = {"cancelled", "canceled", "closed", "stopped", "role_filled", "filled"}


def company_identity(company_name: str, client_email: str, supplied_id: str = "") -> str:
    """Return a stable company grouping key without merging unrelated contacts."""
    if supplied_id.strip():
        return supplied_id.strip()
    normalized = re.sub(r"\s+", " ", company_name).strip().casefold()
    if not normalized:
        normalized = "contact:" + client_email.strip().casefold()
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:20]
    return f"company-{digest}"


def training_date_keys(requirement: dict) -> list[str]:
    """Expand ISO training dates/ranges into stable per-day reservation keys."""
    start_raw = str(requirement.get("timeline_start") or "").strip()
    end_raw = str(requirement.get("timeline_end") or "").strip()
    try:
        start = date.fromisoformat(start_raw[:10]) if start_raw else None
        end = date.fromisoformat(end_raw[:10]) if end_raw else None
    except ValueError:
        start = end = None

    values: set[date] = set()
    if start and end:
        if end < start:
            return []
        if (end - start).days > 2000:
            return []
        current = start
        while current <= end:
            values.add(current)
            current += timedelta(days=1)
    else:
        for field in ("timeline_start", "timeline_end", "training_dates", "preferred_dates", "dates"):
            for raw in re.findall(r"\b\d{4}-\d{2}-\d{2}\b", str(requirement.get(field) or "")):
                try:
                    values.add(date.fromisoformat(raw))
                except ValueError:
                    continue
    return sorted(item.isoformat() for item in values)


async def trainer_has_date_conflict(
    db,
    trainer_id: str,
    requirement: dict,
    *,
    linked_requirements: dict[str, dict] | None = None,
    selected_requirements: list[dict] | None = None,
) -> bool:
    """Check active reservations and legacy selected pipelines for day overlap."""
    dates = set(training_date_keys(requirement))
    requirement_id = str(requirement.get("requirement_id") or "")
    if not trainer_id:
        return False

    reservation_query = {"trainer_id": trainer_id, "requirement_id": {"$ne": requirement_id}}
    if dates:
        reservation_query["$or"] = [
            {"date": {"$in": sorted(dates)}},
            {"hold_type": "dates_unconfirmed"},
        ]
    existing = await db["trainer_date_reservations"].find_one(reservation_query, {"_id": 1})
    if existing:
        return True

    cursor = db["shortlists"].find(
        {"requirement_id": {"$ne": requirement_id}, "top_trainers.trainer_id": trainer_id},
        {"_id": 0, "requirement_id": 1, "training_dates": 1, "timeline_start": 1, "timeline_end": 1, "top_trainers": 1},
    )
    async for shortlist in cursor:
        linked_id = str(shortlist.get("requirement_id") or "")
        if linked_requirements is None:
            linked = await db["requirements"].find_one(
                {"requirement_id": linked_id}, {"_id": 0},
            ) or {}
        else:
            linked = linked_requirements.get(linked_id) or {}
        if str(linked.get("status") or "").strip().lower() in TERMINAL_REQUIREMENT_STATES:
            continue
        linked_selection = linked.get("selected_trainer_id")
        if linked_selection not in (None, "") and str(linked_selection) != str(trainer_id):
            continue
        if linked_selection == "":
            continue
        for trainer in shortlist.get("top_trainers") or []:
            if str(trainer.get("trainer_id") or "") != str(trainer_id):
                continue
            stage = str(trainer.get("pipeline_status") or trainer.get("status") or "").strip().lower()
            if stage not in ACTIVE_BOOKING_STAGES:
                continue
            occupied = set(training_date_keys(linked))
            occupied.update(training_date_keys(shortlist))
            occupied.update(training_date_keys(trainer))
            if not dates or not occupied or dates & occupied:
                return True

    if selected_requirements is None:
        selected_cursor = db["requirements"].find(
            {
                "requirement_id": {"$ne": requirement_id},
                "selected_trainer_id": trainer_id,
            },
            {"_id": 0, "requirement_id": 1, "selected_trainer_id": 1, "status": 1, "training_dates": 1, "preferred_dates": 1, "dates": 1, "timeline_start": 1, "timeline_end": 1},
        )
        selected_rows = [row async for row in selected_cursor]
    else:
        selected_rows = selected_requirements
    for selected_requirement in selected_rows:
        if str(selected_requirement.get("requirement_id") or "") == requirement_id:
            continue
        if str(selected_requirement.get("selected_trainer_id") or "") != str(trainer_id):
            continue
        if str(selected_requirement.get("status") or "").strip().lower() in TERMINAL_REQUIREMENT_STATES:
            continue
        occupied = set(training_date_keys(selected_requirement))
        if not dates or not occupied or dates & occupied:
            return True
    return False


async def _acquire_trainer_reservation_lock(db, trainer_id: str) -> str | None:
    now = datetime.utcnow()
    owner = uuid4().hex
    try:
        result = await db["trainer_reservation_locks"].find_one_and_update(
            {
                "_id": trainer_id,
                "$or": [
                    {"locked_until": {"$lte": now}},
                    {"locked_until": {"$exists": False}},
                ],
            },
            {"$set": {"owner": owner, "locked_until": now + timedelta(minutes=5)}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return owner if result and result.get("owner") == owner else None
    except DuplicateKeyError:
        return None


async def sync_trainer_date_reservations(
    db,
    requirement_id: str,
    trainer_id: str,
    requirement: dict,
    *,
    linked_requirements: dict[str, dict] | None = None,
    selected_requirements: list[dict] | None = None,
) -> tuple[bool, str, list[str]]:
    """Atomically reserve every known training day, or leave no partial hold."""
    dates = training_date_keys(requirement)
    collection = db["trainer_date_reservations"]
    if not trainer_id:
        await collection.delete_many({"requirement_id": requirement_id})
        return True, "trainer_unselected", []
    owner = await _acquire_trainer_reservation_lock(db, trainer_id)
    if not owner:
        return False, "Trainer availability is being updated; retry this selection", []
    try:
        schedule_requirement = {**requirement, "requirement_id": requirement_id}
        if await trainer_has_date_conflict(
            db,
            trainer_id,
            schedule_requirement,
            linked_requirements=linked_requirements,
            selected_requirements=selected_requirements,
        ):
            return False, "Trainer already has an active requirement on overlapping or unconfirmed dates", []

        reservation_ids = [f"{trainer_id}:{day}" for day in dates]
        if not dates:
            reservation_ids = [f"{trainer_id}:UNCONFIRMED"]
            document = {
                "_id": reservation_ids[0],
                "trainer_id": trainer_id,
                "date": None,
                "hold_type": "dates_unconfirmed",
                "requirement_id": requirement_id,
                "company_id": requirement.get("company_id", ""),
                "client_email": requirement.get("client_email", ""),
            }
            try:
                await collection.insert_one(document)
            except DuplicateKeyError:
                existing = await collection.find_one({"_id": reservation_ids[0]}, {"_id": 0, "requirement_id": 1})
                if not existing or existing.get("requirement_id") != requirement_id:
                    return False, "Trainer already has another selection pending date confirmation", []
            await collection.delete_many({"requirement_id": requirement_id, "_id": {"$nin": reservation_ids}})
            return True, "dates_unconfirmed", []

        created_ids: list[str] = []
        for day, reservation_id in zip(dates, reservation_ids):
            document = {
                "_id": reservation_id,
                "trainer_id": trainer_id,
                "date": day,
                "hold_type": "confirmed_dates",
                "requirement_id": requirement_id,
                "company_id": requirement.get("company_id", ""),
                "client_email": requirement.get("client_email", ""),
            }
            try:
                await collection.insert_one(document)
                created_ids.append(reservation_id)
            except DuplicateKeyError:
                existing = await collection.find_one({"_id": reservation_id}, {"_id": 0, "requirement_id": 1})
                if not existing or existing.get("requirement_id") != requirement_id:
                    if created_ids:
                        await collection.delete_many({"_id": {"$in": created_ids}, "requirement_id": requirement_id})
                    return False, f"Trainer {trainer_id} is already reserved for {day} by another requirement", []

        await collection.delete_many({
            "requirement_id": requirement_id,
            "_id": {"$nin": reservation_ids},
        })
        return True, "reserved", dates
    finally:
        await db["trainer_reservation_locks"].delete_one({"_id": trainer_id, "owner": owner})
