from fastapi import APIRouter
from datetime import datetime, timedelta

from app.clients.automations import automation_summary
from app.clients.journeys import journey_summary
from app.clients.requirements_summary import requirements_summary

router = APIRouter()


@router.get("/overview")
async def get_overview_stats():
    now = datetime.utcnow()
    week_ago = now - timedelta(days=7)

    client_counts = await requirements_summary(week_ago)
    journeys = await journey_summary()
    automation_counts = await automation_summary()

    return {
        "customers": {
            "total": client_counts["customers_total"] if client_counts else None,
            "new_this_week": client_counts.get("customers_since") if client_counts else None,
            "available": client_counts is not None,
        },
        "requirements": {
            "total": client_counts["requirements_total"] if client_counts else None,
            "active": client_counts["requirements_active"] if client_counts else None,
            "pending": client_counts["requirements_pending"] if client_counts else None,
            "by_status": client_counts["requirements_by_status"] if client_counts else None,
            "available": client_counts is not None,
        },
        "journeys": {
            "total": journeys["total"] if journeys else None,
            "active": journeys["active"] if journeys else None,
            "available": journeys is not None,
        },
        "automations": {
            "total": automation_counts["total"] if automation_counts else None,
            "active": automation_counts["active"] if automation_counts else None,
            "available": automation_counts is not None,
        },
        "generated_at": now.isoformat(),
    }


@router.get("/activity")
async def get_recent_activity(
    days: int = 7,
):
    since = datetime.utcnow() - timedelta(days=days)
    client_counts = await requirements_summary(since)
    journey_counts = await journey_summary(since)
    return {
        "period_days": days,
        "new_customers": client_counts.get("customers_since") if client_counts else None,
        "new_requirements": client_counts.get("requirements_since") if client_counts else None,
        "client_requirements_available": client_counts is not None,
        "new_journeys": journey_counts.get("since_count") if journey_counts else None,
        "journeys_available": journey_counts is not None,
    }
