"""Interview reminder task — finds due reminders and fires WhatsApp notifications."""
import logging
from datetime import datetime, timedelta

import httpx

from app.celery_app import celery_app
from app.config import get_settings
from app.database import get_db, run_async

logger = logging.getLogger(__name__)
settings = get_settings()

# A "sending" claim left by a killed worker is reclaimed after this.
WHATSAPP_REMINDER_STALE_CLAIM_MINUTES = 15


async def _trainer_phone(db, log: dict) -> str:
    """trainer-service stores the phone only on the interview_reminders record."""
    reminder_id = log.get("reminder_id") or ""
    email_id = log.get("email_id") or ""
    reminder = None
    if reminder_id:
        reminder = await db["interview_reminders"].find_one(
            {"reminder_id": reminder_id}, {"_id": 0, "trainer_phone": 1},
        )
    elif email_id:
        reminder = await db["interview_reminders"].find_one(
            {"email_id": email_id}, {"_id": 0, "trainer_phone": 1},
            sort=[("created_at", -1)],
        )
    return str((reminder or {}).get("trainer_phone") or log.get("trainer_phone") or "").strip()


async def _fetch_and_send_reminders():
    db = get_db()
    now = datetime.utcnow()
    window_end = now + timedelta(hours=settings.INTERVIEW_REMINDER_HOURS_BEFORE)
    stale_before = now - timedelta(minutes=WHATSAPP_REMINDER_STALE_CLAIM_MINUTES)

    # Find email_logs where an interview is scheduled, reminder not yet sent
    # (or its claim is stale), and the interview is within the reminder window
    query = {
        "interview_scheduled": True,
        "$or": [
            {"whatsapp_reminder_status": "pending"},
            {"whatsapp_reminder_status": "sending", "$or": [
                {"whatsapp_reminder_claimed_at": {"$lte": stale_before}},
                {"whatsapp_reminder_claimed_at": {"$exists": False}},
            ]},
        ],
        "interview_at": {"$lte": window_end, "$gte": now},
    }
    logs = await db["email_logs"].find(query).to_list(100)
    sent = failed = 0

    for log in logs:
        trainer_phone = await _trainer_phone(db, log)
        trainer_name = log.get("trainer_name") or "Trainer"
        technology = log.get("technology") or "Training"
        interview_date = str(log.get("interview_date") or log.get("interview_at") or "")
        platform = log.get("platform") or "Online"
        interview_link = log.get("interview_link") or ""
        requirement_id = log.get("requirement_id") or ""
        email_id = log.get("email_id") or ""

        if not trainer_phone:
            logger.warning("No phone for email_id=%s, skipping reminder", email_id)
            continue

        claimed = await db["email_logs"].find_one_and_update(
            {**query, "email_id": email_id, "interview_at": log["interview_at"]},
            {"$set": {"whatsapp_reminder_status": "sending", "whatsapp_reminder_claimed_at": now, "updated_at": now}},
        )
        if not claimed:
            continue

        try:
            resp = httpx.post(
                f"{settings.NOTIFICATION_SERVICE_URL}/api/v1/notifications/whatsapp/interview-reminder",
                json={
                    "trainer_phone": trainer_phone,
                    "trainer_name": trainer_name,
                    "requirement_id": requirement_id,
                    "technology": technology,
                    "date_time": interview_date,
                    "platform": platform,
                    "interview_link": interview_link,
                    "email_id": email_id,
                    "reminder": True,
                },
                timeout=30,
            )
            success = resp.status_code < 400 and resp.json().get("success", False)
        except Exception as exc:
            logger.error("Reminder HTTP call failed for %s: %s", email_id, exc)
            success = False

        status = "sent" if success else "failed"
        await db["email_logs"].update_one(
            {"email_id": email_id, "interview_at": log["interview_at"], "whatsapp_reminder_status": "sending"},
            {"$set": {
                "whatsapp_reminder_status": status,
                "whatsapp_reminder_sent_at": now if success else None,
                "updated_at": now,
            }},
        )
        if success:
            sent += 1
        else:
            failed += 1

    return {"sent": sent, "failed": failed}


@celery_app.task(name="app.tasks.interview_reminders.send_due_reminders", bind=True, max_retries=2)
def send_due_reminders(self):
    try:
        result = run_async(_fetch_and_send_reminders())
        logger.info("Interview reminders: %s", result)
        return result
    except Exception as exc:
        logger.error("Interview reminder task failed: %s", exc)
        raise self.retry(exc=exc, countdown=120)
