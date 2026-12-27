import logging
from datetime import datetime

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


async def requirements_summary(since: datetime | None = None) -> dict | None:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        logger.error("Client requirements summary token is not configured")
        return None
    params = {"since": since.isoformat()} if since else None
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(
                f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/dashboard-summary",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                params=params,
            )
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, dict):
            logger.error("Client requirements service returned an invalid dashboard summary")
            return None
        return payload
    except httpx.HTTPError:
        logger.exception("Client requirements dashboard summary request failed")
        return None
