"""Internal APIs for data owned by the intelligence service."""
from datetime import datetime
from typing import Any, Dict, Literal, Optional

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Query
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel

from app.config import get_settings
from shared.database.service import get_db

router = APIRouter()
settings = get_settings()


class AIUsagePage(BaseModel):
    items: list[Dict[str, Any]]
    total: int


class LeadGroup(BaseModel):
    total: int
    today: int
    recent: list[Dict[str, Any]]


class LeadsSummary(BaseModel):
    client_leads: LeadGroup
    trainer_profile_leads: LeadGroup


def require_internal_token(x_internal_service_token: Optional[str] = Header(None)) -> None:
    expected = settings.INTERNAL_SERVICE_TOKEN
    if not expected or x_internal_service_token != expected:
        raise HTTPException(status_code=403, detail="Forbidden: invalid internal token")


async def _linkedin_request(method: str, path: str, *, params: Optional[dict] = None) -> dict:
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise HTTPException(status_code=503, detail="LinkedIn service contract is not configured")
    url = f"{settings.LINKEDIN_SERVICE_URL.rstrip('/')}/api/v1/internal/leads{path}"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.request(
                method, url, params=params,
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="LinkedIn service unavailable") from exc


@router.get("/ai-usage", response_model=AIUsagePage)
async def list_ai_usage(
    start_at: datetime,
    end_at: datetime,
    limit: int = Query(10000, ge=1, le=10000),
    _: None = Depends(require_internal_token),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    query = {"created_at": {"$gte": start_at, "$lte": end_at}}
    collection = db["ai_usage_logs"]
    total = await collection.count_documents(query)
    cursor = collection.find(query, {"_id": 0}).sort("created_at", 1).limit(limit)
    return AIUsagePage(items=[doc async for doc in cursor], total=total)


@router.get("/leads/summary", response_model=LeadsSummary)
async def leads_summary(
    today_start: datetime,
    _: None = Depends(require_internal_token),
):
    return await _linkedin_request("GET", "/summary", params={"today_start": today_start.isoformat()})


@router.delete("/leads/{collection_name}")
async def clear_leads(
    collection_name: Literal["client_leads", "trainer_profile_leads"],
    _: None = Depends(require_internal_token),
):
    return await _linkedin_request("DELETE", f"/{collection_name}")
