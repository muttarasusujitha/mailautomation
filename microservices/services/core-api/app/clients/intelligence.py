"""HTTP client for intelligence-service internal contracts."""
from datetime import datetime
from typing import Any, Dict

import httpx
from fastapi import HTTPException

from app.config import get_settings

settings = get_settings()


async def list_ai_usage(start_at: datetime, end_at: datetime, limit: int = 10000) -> Dict[str, Any]:
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(status_code=503, detail="Intelligence service contract is not configured")
    url = f"{settings.INTELLIGENCE_SERVICE_URL.rstrip('/')}/api/v1/internal/ai-usage"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                url,
                params={"start_at": start_at.isoformat(), "end_at": end_at.isoformat(), "limit": limit},
                headers={"X-Internal-Service-Token": token},
            )
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"Intelligence service unavailable: {exc}") from exc


async def leads_summary(today_start: datetime) -> Dict[str, Any]:
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(status_code=503, detail="Intelligence service contract is not configured")
    url = f"{settings.INTELLIGENCE_SERVICE_URL.rstrip('/')}/api/v1/internal/leads/summary"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                url,
                params={"today_start": today_start.isoformat()},
                headers={"X-Internal-Service-Token": token},
            )
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"Intelligence service unavailable: {exc}") from exc


async def clear_leads(collection_name: str) -> int:
    if collection_name not in {"client_leads", "trainer_profile_leads"}:
        raise ValueError("Unsupported intelligence collection")
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise HTTPException(status_code=503, detail="Intelligence service contract is not configured")
    url = f"{settings.INTELLIGENCE_SERVICE_URL.rstrip('/')}/api/v1/internal/leads/{collection_name}"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.delete(url, headers={"X-Internal-Service-Token": token})
            response.raise_for_status()
            return int(response.json().get("deleted_count", 0))
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail=f"Intelligence service unavailable: {exc}") from exc
