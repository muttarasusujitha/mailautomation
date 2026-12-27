import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.routes import interview_reminders, trainer_slots
from shared.database.service import init_db, shutdown_db


settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    for collection, keys, options in (
        ("interview_reminders", [("reminder_id", 1)], {}),
        ("interview_reminders", [("interview_at", 1)], {}),
        ("interview_meeting_notes", [("schedule_key", 1), ("created_at", -1)], {}),
        ("trainer_slot_responses", [("requirement_id", 1), ("created_at", -1)], {}),
        ("slots", [("requirement_id", 1), ("trainer_id", 1), ("start_time", 1)], {}),
    ):
        try:
            await db[collection].create_index(keys, **options)
        except Exception:
            logger.exception("Could not prepare interview index for %s", collection)
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Interview Service", version="1.0.0", lifespan=lifespan)
app.include_router(
    interview_reminders.router,
    prefix="/api/v1/interview-reminders",
    tags=["interviews"],
)
app.include_router(
    interview_reminders.schedules_router,
    prefix="/api/v1/interview-schedules",
    tags=["interview-schedules"],
)
app.include_router(
    trainer_slots.router,
    prefix="/api/v1/trainer-slots",
    tags=["trainer-slots"],
)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "interview-service"}
