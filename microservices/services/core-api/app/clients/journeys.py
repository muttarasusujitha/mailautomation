import logging
from datetime import datetime

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


async def journey_summary(since: datetime | None = None) -> dict | None:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        logger.error("Journey summary token is not configured")
        return None
    params = {"since": since.isoformat()} if since else None
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                f"{settings.JOURNEY_SERVICE_URL.rstrip('/')}/api/v1/journeys/internal/summary",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                params=params,
            )
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, dict):
            logger.error("Journey service returned an invalid summary")
            return None
        return payload
    except httpx.HTTPError:
        logger.exception("Journey service summary request failed")
        return None
