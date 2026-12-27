"""Compatibility proxy for the trainer search owned by LinkedIn Service."""
from typing import List, Optional

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.config import get_settings

router = APIRouter()


class FreeSearchRequest(BaseModel):
    domain: Optional[str] = ""
    query: Optional[str] = ""
    location: Optional[str] = ""
    max_results: int = 50
    save_leads: bool = False
    include_domains: Optional[List[str]] = None


@router.post("/search")
async def free_search_trainers(payload: FreeSearchRequest):
    settings = get_settings()
    url = f"{settings.LINKEDIN_SERVICE_URL.rstrip('/')}/api/v1/intelligence/trainers/search"
    try:
        async with httpx.AsyncClient(timeout=180) as client:
            response = await client.post(
                url,
                json=payload.dict(),
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="LinkedIn search service unavailable") from exc
