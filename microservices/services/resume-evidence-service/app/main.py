from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.routes.resume_uploads import router as resume_uploads_router
from shared.database.service import init_db, shutdown_db
from app.config import get_settings


settings = get_settings()


@asynccontextmanager
async def lifespan(_app):
    db = await init_db(settings)
    await db["resume_uploads"].create_index([("upload_id", 1)], sparse=True)
    await db["resume_uploads"].create_index([("trainer_id", 1), ("created_at", -1)])
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Resume Evidence Service", version="1.0.0", lifespan=lifespan)
app.include_router(resume_uploads_router, prefix="/api/v1/resume-uploads", tags=["resume-evidence"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
