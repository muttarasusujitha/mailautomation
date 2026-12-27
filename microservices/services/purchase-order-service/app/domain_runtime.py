from contextlib import asynccontextmanager
import logging

from fastapi import APIRouter, FastAPI

from app.config import get_settings
from app.routes import purchase_orders
from shared.database.service import init_db, shutdown_db


settings = get_settings()
logger = logging.getLogger(__name__)


def _without_invoice_from_po(source: APIRouter) -> APIRouter:
    selected = APIRouter()
    selected.routes.extend(route for route in source.routes if not route.path.endswith("/generate-invoice"))
    return selected


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    try:
        await db["purchase_orders"].create_index([("requirement_id", 1), ("created_at", -1)])
    except Exception:
        logger.exception("Could not prepare purchase-order indexes")
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Purchase Order Service", version="1.0.0", lifespan=lifespan)
app.include_router(
    _without_invoice_from_po(purchase_orders.router),
    prefix="/api/v1/purchase-orders",
    tags=["purchase-orders"],
)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "purchase-order-service"}
