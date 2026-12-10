"""Celery application — broker is Redis, beat schedule drives all periodic tasks."""
from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "scheduler",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.tasks.reminders",
        "app.tasks.inbox_poll",
        "app.tasks.interview_reminders",
        "app.tasks.meet_start_notices",
        "app.tasks.no_show_notices",
        "app.tasks.agent_orchestrator",
        "app.tasks.requirement_archive",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    worker_prefetch_multiplier=1,
    task_acks_late=True,
    # A hung job must not hold one of the shared worker slots forever. The
    # longest single HTTP timeout is 300s (inbox poll, ToC correction).
    task_soft_time_limit=600,
    task_time_limit=660,
)

# ── Beat schedule ──────────────────────────────────────────────────────────────
celery_app.conf.beat_schedule = {
    "archive-client-markdown": {
        "task": "app.tasks.requirement_archive.sync_markdown",
        "schedule": crontab(minute="*/5"),
    },
    "archive-client-requirements": {
        "task": "app.tasks.requirement_archive.sync_requirements",
        "schedule": crontab(minute="*/5"),
    },
    # Reconcile agent recommendations and execute only validated allowlisted
    # actions (currently due interview notices); decision records deduplicate runs.
    "agent-orchestrator-every-five-minutes": {
        "task": "app.tasks.agent_orchestrator.run_agent_orchestrator",
        "schedule": crontab(minute="*/5"),
        "args": [],
    },
    # Poll Gmail on a sustainable cadence. Each run is bounded in inbox_poll
    # so Gmail's per-user API quota is not exhausted during a backlog.
    "poll-inbox-every-three-minutes": {
        "task": "app.tasks.inbox_poll.poll_inbox",
        "schedule": crontab(minute="*/3"),
        "args": [],
    },
    # Check and send interview reminders every 10 minutes
    "interview-reminders-every-10-min": {
        "task": "app.tasks.interview_reminders.send_due_reminders",
        "schedule": crontab(minute="*/10"),
        "args": [],
    },
    # Send Google Meet join notices about 5 minutes before each interview.
    "meet-start-notices-every-minute": {
        "task": "app.tasks.meet_start_notices.send_due_start_notices",
        "schedule": crontab(minute="*"),
        "args": [],
    },
    # Send a no-show notice only when the authenticated Meet bot observed a
    # readable participant list and could not find the participant's identity.
    "interview-no-show-checks-every-minute": {
        "task": "app.tasks.no_show_notices.send_due_no_show_notices",
        "schedule": crontab(minute="*"),
        "args": [],
    },
    # Daily cleanup of old processed logs (2 AM UTC)
    "daily-log-cleanup": {
        "task": "app.tasks.reminders.cleanup_old_logs",
        "schedule": crontab(hour=2, minute=0),
        "args": [],
    },
    # First trainer follow-up for unanswered Mail 1 after 6 hours.
    # Checked hourly; each original Mail 1 can produce this follow-up only once.
    "trainer-followup-1-hourly": {
        "task": "app.tasks.reminders.send_followup_reminders",
        "schedule": crontab(minute=0),
        "args": [],
    },
    # Second and final trainer follow-up 24 hours after the first follow-up.
    # Checked hourly; each original Mail 1 can produce this follow-up only once.
    "trainer-followup-2-hourly": {
        "task": "app.tasks.reminders.send_followup2_reminders",
        "schedule": crontab(minute=0),
        "args": [],
    },
    # Retry failed first trainer outreach without requiring the AI Pipeline page to be open.
    "trainer-mail1-retry-every-five-minutes": {
        "task": "app.tasks.reminders.retry_failed_mail1",
        "schedule": crontab(minute="*/5"),
        "args": [],
    },
    # Deliver a corrected ToC to trainers whose Mail 1 succeeded without a workbook.
    "trainer-toc-correction-hourly": {
        "task": "app.tasks.reminders.send_missing_toc_followups",
        "schedule": crontab(minute=15),
        "args": [],
    },
}
