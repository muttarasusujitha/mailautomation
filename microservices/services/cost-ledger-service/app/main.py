from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.routes import analytics
from shared.database.service import init_db, shutdown_db

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    await db["expense_logs"].create_index([("created_at", 1)])
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Cost Ledger Service", version="1.0.0", lifespan=lifespan)
app.include_router(analytics.router, prefix="/api/v1/cost-ledger", tags=["cost-ledger"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
