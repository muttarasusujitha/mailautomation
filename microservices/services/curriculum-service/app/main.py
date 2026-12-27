import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from app.config import get_settings
from app.routes import toc, toc_extended
from shared.database.service import init_db, shutdown_db


settings = get_settings()
logger = logging.getLogger(__name__)


def _is_lab_cost(path: str) -> bool:
    return path.startswith("/lab-cost/") or path in {"/generate-lab-cost", "/ai-pricing/evidence"}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    try:
        await db["toc_generations"].create_index(
            [("toc_reuse_key", 1), ("generation_mode", 1), ("toc.quality.status", 1), ("created_at", -1)]
        )
    except Exception:
        logger.exception("Could not prepare curriculum indexes")
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Curriculum Service", version="1.0.0", lifespan=lifespan)
app.include_router(toc.router, prefix="/api/v1/toc", tags=["toc"])
curriculum_router = APIRouter()
curriculum_router.routes.extend(route for route in toc_extended.router.routes if not _is_lab_cost(route.path))
app.include_router(curriculum_router, prefix="/api/v1/toc", tags=["toc-extended"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": "curriculum-service"}
