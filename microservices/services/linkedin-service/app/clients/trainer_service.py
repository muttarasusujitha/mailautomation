"""Authenticated, bounded trainer evidence APIs used by LinkedIn workflows."""
import httpx

from app.config import get_settings


async def outreach_evidence(*, trainer_ids: list[str] | None = None, topics: list[str] | None = None,
                            email: str = "", limit: int = 5) -> list[dict]:
    settings = get_settings()
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise RuntimeError("INTERNAL_SERVICE_TOKEN is required for trainer evidence")
    params: list[tuple[str, str]] = [("limit", str(max(1, min(limit, 10))))]
    if email:
        params.append(("email", email))
    for trainer_id in trainer_ids or []:
        params.append(("trainer_ids", str(trainer_id)))
    for topic in topics or []:
        params.append(("topics", str(topic)))
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.get(
            f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/trainers/internal/outreach-evidence",
            params=params,
            headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
        )
        response.raise_for_status()
        result = response.json()
    trainers = result.get("trainers") if isinstance(result, dict) else None
    return trainers if isinstance(trainers, list) else []
