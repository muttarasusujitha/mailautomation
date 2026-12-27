import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.routes.worker_state import router as worker_state_router
from shared import agent_runtime
from shared.database.service import init_db, shutdown_db

settings = get_settings()
logger = logging.getLogger(__name__)
worker_only_paths = {"/run", "/agents/{agent_role}/run"}
agent_runtime.router.routes = [
    route for route in agent_runtime.router.routes if route.path not in worker_only_paths
]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    indexes = [
        [("created_at", -1)],
        [("agent_role", 1), ("created_at", -1)],
        [("orchestration_id", 1), ("created_at", -1)],
        [("entity_type", 1), ("entity_id", 1)],
        [("requires_human", 1), ("created_at", -1)],
    ]
    for keys in indexes:
        try:
            await db["agent_decisions"].create_index(keys, background=True, sparse=keys[0][0] == "orchestration_id")
        except Exception as exc:
            logger.warning("Skipping agent decision index %s: %s", keys, exc)
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Agent Control Service", version="1.0.0", lifespan=lifespan)
app.include_router(agent_runtime.router, prefix="/api/v1/agent-orchestrator", tags=["agent-control"])
app.include_router(worker_state_router, prefix="/api/v1/agent-orchestrator")


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
