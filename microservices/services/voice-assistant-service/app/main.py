from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.routes.voice_ai import router
from shared.database.service import init_db, shutdown_db


settings = get_settings()


@asynccontextmanager
async def lifespan(_app):
    await init_db(settings)
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Voice Assistant Service", version="1.0.0", lifespan=lifespan)
app.include_router(router, prefix="/api/v1/voice-ai", tags=["voice-ai"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
