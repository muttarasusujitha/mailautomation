from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.routes import journeys
from shared.database.service import init_db, shutdown_db


settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    await db.journeys.create_index([("customer_id", 1), ("created_at", -1)])
    await db.journeys.create_index([("status", 1), ("created_at", -1)])
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Journey Service", version="1.0.0", lifespan=lifespan)
app.include_router(journeys.router, prefix="/api/v1/journeys", tags=["journeys"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
