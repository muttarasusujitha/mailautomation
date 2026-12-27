"""Durable, deterministic workflow control plane for specialist workers."""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.workflows import router as workflow_router
from shared.database.service import get_db, init_db, shutdown_db

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db(settings)
    db = await get_db()
    await db["workflow_runs"].create_index("workflow_id", unique=True)
    await db["workflow_runs"].create_index("idempotency_key", unique=True, sparse=True)
    await db["workflow_runs"].create_index([("status", 1), ("updated_at", 1)])
    await db["orchestration_runs"].create_index("orchestration_id", unique=True)
    await db["orchestration_runs"].create_index([("status", 1), ("created_at", -1)])
    yield
    await shutdown_db()


app = FastAPI(
    title="TrainerSync Workflow Orchestrator",
    description="Deterministic workflow state, task claims, evidence and approval gates.",
    version="1.0.0",
    lifespan=lifespan,
)
app.include_router(workflow_router, prefix="/api/v1/workflows", tags=["workflows"])


@app.get("/health")
async def health():
    db = await get_db()
    await db.command("ping")
    return {"status": "ok", "service": settings.SERVICE_NAME}
