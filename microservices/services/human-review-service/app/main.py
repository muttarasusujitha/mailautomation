from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.routes import internal, review_queue
from shared.database.service import init_db, shutdown_db

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    await db["human_review_queue"].create_index([("status", 1), ("priority_score", -1), ("created_at", 1)])
    await db["human_review_queue"].create_index([("status", 1), ("reviewed_at", -1)])
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="Human Review Service", version="1.0.0", lifespan=lifespan)
app.include_router(review_queue.router)
app.include_router(internal.router, prefix="/api/v1/admin/review-queue", tags=["review-queue-internal"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
