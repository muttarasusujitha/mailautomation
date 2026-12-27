"""Dashboard analytics and stats endpoints."""
import logging
import asyncio
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Query

from app.clients.finance import purchase_order_dashboard
from app.clients import dashboard_summaries

router = APIRouter()
logger = logging.getLogger(__name__)
CLOSED_REQUIREMENT_STATUSES = ["closed", "fulfilled", "completed", "cancelled"]

# ─── helpers ──────────────────────────────────────────────────────────────────

def _safe_pct(a: int, b: int) -> float:
    return round(a * 100 / b, 1) if b else 0.0


def _safe_float(value: Any) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _parse_date(value: Optional[str], fallback: datetime) -> datetime:
    if not value:
        return fallback
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        return fallback


def _range_from_params(preset: str, start_date: Optional[str], end_date: Optional[str]) -> tuple[datetime, datetime]:
    now = datetime.utcnow()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    key = (preset or "month").lower()
    if key == "today":
        start = today
    elif key == "week":
        start = today - timedelta(days=today.weekday())
    elif key == "custom":
        start = _parse_date(start_date, today.replace(day=1))
    else:
        start = today.replace(day=1)

    if key == "custom":
        end = _parse_date(end_date, now).replace(hour=23, minute=59, second=59, microsecond=999999)
    else:
        end = now
    if end < start:
        start, end = (
            end.replace(hour=0, minute=0, second=0, microsecond=0),
            start.replace(hour=23, minute=59, second=59, microsecond=999999),
        )
    return start, end


def _date_bucket(date_value: datetime, start: datetime, end: datetime) -> str:
    if (end - start).days <= 1:
        return date_value.strftime("%d %b")
    monday = date_value - timedelta(days=date_value.weekday())
    return monday.strftime("%d %b")


@router.get("/stats")
async def dashboard_stats():
    """Quick KPI numbers for the top-of-page dashboard cards."""
    now = datetime.utcnow()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    week_ago = now - timedelta(days=7)
    summaries = await asyncio.gather(
        dashboard_summaries.requirements_summary(week_ago),
        dashboard_summaries.trainer_summary(week_ago),
        dashboard_summaries.resume_summary(week_ago),
        dashboard_summaries.client_lead_summary(today_start),
        dashboard_summaries.trainer_lead_summary(week_ago),
        dashboard_summaries.email_summary(week_ago, today_start),
        dashboard_summaries.whatsapp_summary(),
    )
    requirement, trainer, resume, client_lead, trainer_lead, email, whatsapp = summaries

    total_req = int(requirement.get("requirements_total", 0))
    status_counts = requirement.get("requirements_by_status", {})
    active_req = sum(int(status_counts.get(status, 0)) for status in ["active", "open", "pending"])
    closed_req = sum(int(status_counts.get(status, 0)) for status in CLOSED_REQUIREMENT_STATUSES)
    selected_count = int(requirement.get("requirements_selected", 0))
    new_req_week = int(requirement.get("requirements_since", 0))
    total_trainers = int(trainer.get("total", 0))
    confirmed_trainers = int(trainer.get("confirmed", 0))
    uploaded_resume_records = int(resume.get("total", 0))
    trainer_leads = int(trainer_lead.get("total", 0))
    recent_trainer_leads = trainer_lead.get("recent", [])
    new_trainers_week = max(
        int(trainer.get("confirmed_since", 0)), int(resume.get("since", 0)), int(trainer_lead.get("since", 0)),
    )
    total_emails_sent = int(email.get("sent_total", 0))
    emails_this_week = int(email.get("sent_since", 0))
    failed_emails = int(email.get("failed", 0))
    total_replies = int(email.get("replies_total", 0))
    replies_this_week = int(email.get("replies_since", 0))
    total_client_requests = int(email.get("client_requests_total", 0))
    client_requests_today = int(email.get("client_requests_today", 0))
    client_needs_attention = int(email.get("client_needs_attention", 0))
    client_pending = int(email.get("client_pending", 0))
    client_requirements_created = int(email.get("client_requirements_created", 0))
    inbox_pending = int(email.get("inbox_pending", 0))
    linkedin_client_requests = int(client_lead.get("total", 0))
    linkedin_client_today = int(client_lead.get("since", 0))
    recent_client_leads = client_lead.get("recent", [])
    total_shortlists = int(trainer.get("shortlists_total", 0))
    wa_sent = int(whatsapp.get("sent", 0))
    wa_failed = int(whatsapp.get("failed", 0))
    wa_skipped = int(whatsapp.get("skipped", 0))
    wa_total = int(whatsapp.get("total", 0))
    wa_replies = int(whatsapp.get("replies", 0))

    return {
        "success": True,
        "generated_at": now.isoformat(),
        # Compatibility fields for older dashboard bundles that predate the
        # nested KPI response shape below.
        "total_trainers": total_trainers,
        "total_requirements": total_req,
        "active_requirements": active_req,
        "closed_requirements": closed_req,
        "total_emails_sent": total_emails_sent,
        "total_emails_failed": failed_emails,
        "emails_sent_this_week": emails_this_week,
        "pending_review": 0,
        "interested_count": 0,
        "contacted_count": total_emails_sent,
        "confirmed_count": selected_count,
        "declined_count": 0,
        "requirements": {
            "total": total_req,
            "active": active_req,
            "closed": closed_req,
            "new_this_week": new_req_week,
            "selection_rate_pct": _safe_pct(selected_count, total_req),
        },
        "trainers": {
            "total": total_trainers,
            "confirmed": confirmed_trainers,
            "uploaded_resumes": uploaded_resume_records,
            "leads": trainer_leads,
            "new_this_week": new_trainers_week,
            "recent_linkedin": recent_trainer_leads,
        },
        "emails": {
            "total_sent": total_emails_sent,
            "sent_this_week": emails_this_week,
            "failed": failed_emails,
            "total_replies": total_replies,
            "replies_this_week": replies_this_week,
            "inbox_pending": inbox_pending,
        },
        "total_replies": total_replies,
        "client_requests": {
            # Keep the request KPI aligned with the inbox and latest-request
            # list. LinkedIn prospects are leads, not received client requests.
            "total": total_client_requests,
            "inbox": total_client_requests,
            "today": client_requests_today,
            "pending_approval": client_pending,
            "needs_attention": client_needs_attention,
            "requirements_created": client_requirements_created,
            "linkedin_total": linkedin_client_requests,
            "linkedin_today": linkedin_client_today,
            "recent_linkedin": recent_client_leads,
        },
        "shortlists": {
            "total": total_shortlists,
            "trainers_selected": selected_count,
        },
        "whatsapp": {
            "total_sent": wa_sent,
            "sent": wa_sent,
            "failed": wa_failed,
            "skipped": wa_skipped,
            "replies": wa_replies,
            "total_attempted": wa_total,
            "total": wa_total,
        },
    }


@router.get("/analytics")
async def dashboard_analytics(
    days: int = Query(30, ge=1, le=365),
    preset: str = Query("month"),
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
):
    """Time-series analytics for the dashboard charts."""
    now = datetime.utcnow()
    start, end = _range_from_params(preset, start_date, end_date)
    since = start
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    po_summary = await purchase_order_dashboard(month_start, now)
    po_docs = po_summary.get("purchase_orders", [])
    po_req_ids = [doc.get("requirement_id") for doc in po_docs if doc.get("requirement_id")]
    requirement_analytics, trainer_analytics, email_analytics, whatsapp_analytics, ai_usage, expense_summary = await asyncio.gather(
        dashboard_summaries.requirements_analytics(start, end, po_req_ids),
        dashboard_summaries.trainer_analytics(),
        dashboard_summaries.email_analytics(start, end),
        dashboard_summaries.whatsapp_analytics(start, end),
        dashboard_summaries.ai_usage_logs(start, end),
        dashboard_summaries.expense_logs(start, end),
    )
    requirement_docs = requirement_analytics.get("items", [])
    req_series_counts: Dict[str, int] = {}
    for document in requirement_docs:
        created_at = _as_datetime(document.get("created_at"))
        if isinstance(created_at, datetime) and start <= created_at <= end:
            day = created_at.strftime("%Y-%m-%d")
            req_series_counts[day] = req_series_counts.get(day, 0) + 1
    req_series = [{"date": day, "requirements": count} for day, count in sorted(req_series_counts.items())]
    email_series = email_analytics.get("emails_over_time", [])
    reply_series = email_analytics.get("email_replies_over_time", [])
    reply_rate_trend = email_analytics.get("reply_rate_trend", [])
    req_by_status = requirement_analytics.get("by_status", {})
    trainer_stages = trainer_analytics.get("stages", {})
    total_open = int(requirement_analytics.get("total_open", 0))
    total_closed = int(requirement_analytics.get("total_closed", 0))
    total_in_pipeline = int(trainer_analytics.get("total_in_pipeline", 0))
    req_by_id = {doc.get("requirement_id"): doc for doc in requirement_docs if doc.get("requirement_id")}
    close_days = []
    for po in po_docs:
        po_date = _as_datetime(po.get("created_at") or po.get("updated_at"))
        req_date = _as_datetime(req_by_id.get(po.get("requirement_id"), {}).get("created_at"))
        if isinstance(po_date, datetime) and isinstance(req_date, datetime) and po_date >= req_date:
            close_days.append((po_date - req_date).total_seconds() / 86400)
    average_days_to_close = round(sum(close_days) / len(close_days), 1) if close_days else 0.0

    po_month_docs = po_summary.get("monthly_purchase_orders", [])
    po_month = {
        "count": len(po_month_docs),
        "value": round(sum(_safe_float(doc.get("total_amount")) for doc in po_month_docs), 2),
        "currency": "INR",
    }


    weekly_map: Dict[str, Dict[str, Any]] = {}
    categories: Dict[str, int] = {}
    for doc in requirement_docs:
        created_at = _as_datetime(doc.get("created_at"))
        if isinstance(created_at, datetime) and start <= created_at <= end:
            bucket = _date_bucket(created_at, start, end)
            weekly_map.setdefault(bucket, {"week": bucket, "opened": 0, "closed": 0})["opened"] += 1
        updated_at = _as_datetime(doc.get("updated_at"))
        status = (doc.get("status") or "").lower()
        if status in CLOSED_REQUIREMENT_STATUSES and isinstance(updated_at, datetime) and start <= updated_at <= end:
            bucket = _date_bucket(updated_at, start, end)
            weekly_map.setdefault(bucket, {"week": bucket, "opened": 0, "closed": 0})["closed"] += 1
        category = doc.get("technology_needed") or doc.get("domain") or doc.get("title") or "Uncategorised"
        categories[category] = categories.get(category, 0) + 1
    requirements_weekly = list(weekly_map.values())
    category_breakdown = [
        {"name": key, "value": value}
        for key, value in sorted(categories.items(), key=lambda item: item[1], reverse=True)[:8]
    ]
    pipeline_funnel = [
        {"stage": key.replace("_", " ").title(), "value": value}
        for key, value in trainer_stages.items()
    ]

    wa_total = int(whatsapp_analytics.get("total", 0))
    wa_delivered = int(whatsapp_analytics.get("delivered", 0))
    wa_sent = int(whatsapp_analytics.get("sent", 0))
    wa_failed = int(whatsapp_analytics.get("failed", 0))
    whatsapp = {
        "total": wa_total,
        "sent": wa_sent,
        "delivered": wa_delivered,
        "failed": wa_failed,
        "delivery_rate": _safe_pct(wa_delivered, wa_total),
    }
    expense_logs = expense_summary.get("items", [])
    ai_logs = ai_usage.get("items", [])
    buckets = {"whatsapp": 0.0, "teams": 0.0, "gemini": 0.0, "storage": 0.0}
    counts = {"whatsapp": wa_total, "teams": 0, "gemini": len(ai_logs), "storage": 0}
    weekly_expenses: Dict[str, Dict[str, Any]] = {}
    for doc in expense_logs:
        key = str(doc.get("category") or doc.get("service") or "").lower()
        amount = _safe_float(doc.get("cost_inr") or doc.get("amount_inr") or doc.get("cost") or doc.get("amount"))
        if "whatsapp" in key:
            bucket_key = "whatsapp"
        elif "team" in key:
            bucket_key = "teams"
        elif "gemini" in key or "ai" in key:
            bucket_key = "gemini"
        else:
            bucket_key = "storage"
        buckets[bucket_key] += amount
        counts[bucket_key] += 1
        created_at = _as_datetime(doc.get("created_at"))
        if isinstance(created_at, datetime):
            week = _date_bucket(created_at, start, end)
            row = weekly_expenses.setdefault(week, {"week": week, "whatsapp": 0, "teams": 0, "gemini": 0, "storage": 0})
            row[bucket_key] += amount
    for doc in ai_logs:
        amount = _safe_float(doc.get("cost_inr") or doc.get("amount_inr"))
        buckets["gemini"] += amount
        created_at = _as_datetime(doc.get("created_at"))
        if amount and isinstance(created_at, datetime):
            week = _date_bucket(created_at, start, end)
            row = weekly_expenses.setdefault(week, {"week": week, "whatsapp": 0, "teams": 0, "gemini": 0, "storage": 0})
            row["gemini"] += amount

    expenses = {
        "currency": "INR",
        "estimated": False,
        "total": round(sum(buckets.values()), 2),
        "communication_total": round(buckets["whatsapp"] + buckets["teams"], 2),
        "ai_total": round(buckets["gemini"], 2),
        "storage_total": round(buckets["storage"], 2),
        "items": [
            {"key": "whatsapp", "label": "WhatsApp", "cost": round(buckets["whatsapp"], 2), "count": counts["whatsapp"], "unit": "logs", "note": "Only explicit WhatsApp cost logs are summed."},
            {"key": "teams", "label": "Teams", "cost": round(buckets["teams"], 2), "count": counts["teams"], "unit": "logs", "note": "Only explicit Teams cost logs are summed."},
            {"key": "gemini", "label": "Gemini AI", "cost": round(buckets["gemini"], 2), "count": counts["gemini"], "unit": "logs", "note": "Only logged INR AI cost fields are summed."},
            {"key": "client_storage", "label": "Client Inbox Storage", "cost": round(buckets["storage"], 2), "count": counts["storage"], "unit": "logs", "note": "Only explicit storage cost logs are summed."},
        ],
        "weekly": list(weekly_expenses.values()),
    }

    return {
        "success": True,
        "period_days": days,
        "since": since.isoformat(),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "status_cards": {
            "total_open": total_open,
            "total_closed": total_closed,
            "total_in_pipeline": total_in_pipeline,
            "average_days_to_close": average_days_to_close,
        },
        "requirements_weekly": requirements_weekly,
        "pipeline_funnel": pipeline_funnel,
        "category_breakdown": category_breakdown,
        "reply_rate_trend": reply_rate_trend,
        "whatsapp": whatsapp,
        "po_month": po_month,
        "expenses": expenses,
        "requirements_over_time": req_series,
        "emails_over_time": email_series,
        "email_replies_over_time": reply_series,
        "requirements_by_status": req_by_status,
        "trainer_pipeline_stages": trainer_stages,
    }
