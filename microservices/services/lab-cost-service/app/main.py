import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from app.config import get_settings
from app.routes import toc_extended
from shared.database.service import init_db, shutdown_db


settings = get_settings()
logger = logging.getLogger(__name__)


def _is_lab_cost(path: str) -> bool:
    return path.startswith("/lab-cost/") or path in {"/generate-lab-cost", "/ai-pricing/evidence"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    try:
        await db["lab_cost_requests"].create_index([("requirement_id", 1), ("updated_at", -1)])
        await db["lab_cost_requests"].create_index("source_email_id", sparse=True)
    except Exception:
        logger.exception("Could not prepare lab-cost indexes")
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Lab Cost Service", version="1.0.0", lifespan=lifespan)
lab_cost_router = APIRouter()
lab_cost_router.routes.extend(route for route in toc_extended.router.routes if _is_lab_cost(route.path))
app.include_router(lab_cost_router, prefix="/api/v1/toc", tags=["lab-cost"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": "lab-cost-service"}
