"""Shared company and schedule helpers for independent client requirements."""

from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta

from pymongo.errors import DuplicateKeyError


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


async def sync_trainer_date_reservations(
    db,
    requirement_id: str,
    trainer_id: str,
    requirement: dict,
) -> tuple[bool, str, list[str]]:
    """Atomically reserve every known training day, or leave no partial hold."""
    dates = training_date_keys(requirement)
    collection = db["trainer_date_reservations"]
    if not trainer_id:
        await collection.delete_many({"requirement_id": requirement_id})
        return True, "trainer_unselected", []
    if not dates:
        await collection.delete_many({"requirement_id": requirement_id})
        return True, "dates_unconfirmed", []

    created_ids: list[str] = []
    reservation_ids = [f"{trainer_id}:{day}" for day in dates]
    for day, reservation_id in zip(dates, reservation_ids):
        document = {
            "_id": reservation_id,
            "trainer_id": trainer_id,
            "date": day,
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
