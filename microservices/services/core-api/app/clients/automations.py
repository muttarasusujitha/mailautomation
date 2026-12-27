import logging

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)


async def automation_summary() -> dict | None:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        logger.error("Automation summary token is not configured")
        return None
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.get(
                f"{settings.AUTOMATION_SERVICE_URL.rstrip('/')}/api/v1/automations/internal/summary",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
            response.raise_for_status()
            payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("total"), int) or not isinstance(payload.get("active"), int):
            logger.error("Automation service returned an invalid summary")
            return None
        return payload
    except httpx.HTTPError:
        logger.exception("Automation service summary request failed")
        return None
