from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.routes import automations
from shared.database.service import init_db, shutdown_db


settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    await db.automations.create_index([("is_active", 1), ("created_at", -1)])
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Automation Service", version="1.0.0", lifespan=lifespan)
app.include_router(automations.router, prefix="/api/v1/automations", tags=["automations"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
