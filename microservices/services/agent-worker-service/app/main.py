from fastapi import FastAPI

from app.config import get_settings
from app.agent_orchestrator import router as agent_router
from shared.database.service import get_db

settings = get_settings()


app = FastAPI(
    title=f"{settings.AGENT_ROLE} worker",
    description="Role-scoped agent execution worker.",
    version="1.0.0",
)
app.include_router(agent_router, prefix="/api/v1/agent-orchestrator", tags=["agent-worker"])

# Workers persist decision state only through agent-control's authenticated
# contract. Keep admin/read routes and local Mongo dependencies out of workers.
worker_paths = {"/run", "/agents/{agent_role}/run", "/roles", "/tools"}
agent_router.routes = [route for route in agent_router.routes if route.path in worker_paths]


async def _no_worker_database():
    return None


app.dependency_overrides[get_db] = _no_worker_database


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME, "agent_role": settings.AGENT_ROLE}
