"""Authenticated operations for LinkedIn-owned lead records."""
from datetime import datetime
import hmac
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.config import get_settings
from shared.database.service import get_db

router = APIRouter()
settings = get_settings()


def _authorize(token: Optional[str]) -> None:
    expected = settings.INTERNAL_SERVICE_TOKEN
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(401, "Valid internal service token required")


async def _group(db: AsyncIOMotorDatabase, collection_name: str, today_start: datetime) -> Dict[str, Any]:
    collection = db[collection_name]
    total = await collection.count_documents({})
    today = await collection.count_documents({"created_at": {"$gte": today_start}})
    recent = await collection.find({}, {"_id": 0}).sort("created_at", -1).limit(5).to_list(length=5)
    return {"total": total, "today": today, "recent": recent}


@router.get("/internal/leads/summary")
async def leads_summary(
    today_start: datetime,
    x_internal_service_token: Optional[str] = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _authorize(x_internal_service_token)
    return {
        "client_leads": await _group(db, "client_leads", today_start),
        "trainer_profile_leads": await _group(db, "trainer_profile_leads", today_start),
    }


@router.delete("/internal/leads/{collection_name}")
async def clear_leads(
    collection_name: Literal["client_leads", "trainer_profile_leads"],
    x_internal_service_token: Optional[str] = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _authorize(x_internal_service_token)
    result = await db[collection_name].delete_many({})
    return {"deleted_count": result.deleted_count}
