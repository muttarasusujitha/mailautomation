from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.agent_orchestrator import router as agent_router
from shared.database.service import init_db as connect_service_db, shutdown_db

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_service_db(settings)
    yield
    await shutdown_db()


app = FastAPI(
    title=f"{settings.AGENT_ROLE} worker",
    description="Role-scoped agent execution worker.",
    version="1.0.0",
    lifespan=lifespan,
)
app.include_router(agent_router, prefix="/api/v1/agent-orchestrator", tags=["agent-worker"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME, "agent_role": settings.AGENT_ROLE}
