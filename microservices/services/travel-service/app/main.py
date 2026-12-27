import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.routes import internal, travel_booking
from app.config import get_settings
from shared.database.service import init_db, shutdown_db


settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    try:
        await db["travel_booking_tasks"].create_index("booking_task_id", unique=True)
        await db["travel_booking_tasks"].create_index([("status", 1), ("updated_at", -1)])
    except Exception:
        logger.exception("Could not prepare travel booking indexes")
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Travel Service", version="1.0.0", lifespan=lifespan)
app.include_router(travel_booking.router, prefix="/api/v1/travel", tags=["travel"])
app.include_router(internal.router, prefix="/api/v1/travel")


@app.get("/health")
async def health():
    return {"status": "ok", "service": "travel-service"}
