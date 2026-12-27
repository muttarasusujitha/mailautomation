import hmac
from datetime import datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.config import get_settings
from shared.database.service import get_db

router = APIRouter()


@router.get("/internal/expenses")
async def list_expenses(
    start_at: datetime,
    end_at: datetime,
    limit: int = Query(10000, ge=1, le=10000),
    x_internal_service_token: Optional[str] = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token or not hmac.compare_digest(
        settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token
    ):
        raise HTTPException(401, "Valid internal service token required")
    query: Dict[str, Any] = {"created_at": {"$gte": start_at, "$lte": end_at}}
    items = await db["expense_logs"].find(query, {"_id": 0}).sort("created_at", 1).limit(limit).to_list(limit)
    return {"items": items, "total": len(items)}
