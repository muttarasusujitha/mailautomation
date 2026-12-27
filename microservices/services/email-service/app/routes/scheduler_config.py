"""Scheduler configuration — read and write polling/automation schedule."""
from typing import Optional

from fastapi import APIRouter
from pydantic import BaseModel

from app.clients.admin_settings import get_admin_settings, update_scheduler_settings

router = APIRouter()


class SchedulerConfigUpdate(BaseModel):
    inbox_poll_interval_minutes: Optional[int] = None
    auto_send_enabled: Optional[bool] = None
    auto_send_confidence_threshold: Optional[float] = None
    followup_days: Optional[int] = None
    interview_reminder_hours_before: Optional[int] = None
    daily_followup_time_utc: Optional[str] = None


@router.get("/config")
async def get_scheduler_config():
    doc = await get_admin_settings()
    cfg = doc.get("schedulerCfg") or {}
    auto_send_value = (doc.get("clientInboxCfg") or {}).get("autoSendEnabled")
    if auto_send_value is None:
        auto_send_value = (doc.get("autoSendCfg") or {}).get("enabled")
    if auto_send_value is None:
        auto_send_value = cfg.get("autoSendEnabled")
    return {
        "success": True,
        "config": {
            "inbox_poll_interval_minutes": cfg.get("inboxPollIntervalMinutes", 5),
            "auto_send_enabled": bool(auto_send_value) if auto_send_value is not None else False,
            "auto_send_confidence_threshold": cfg.get("autoSendConfidenceThreshold", 0.7),
            "followup_days": cfg.get("followupDays", 3),
            "interview_reminder_hours_before": cfg.get("interviewReminderHoursBefore", 1),
            "daily_followup_time_utc": cfg.get("dailyFollowupTimeUtc", "09:00"),
        },
    }


@router.post("/config")
async def save_scheduler_config(
    payload: SchedulerConfigUpdate,
):
    update = payload.model_dump(exclude_none=True)
    await update_scheduler_settings(update)
    return {"success": True, "message": "Scheduler config saved."}
