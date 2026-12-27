from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI

from app.config import get_settings
from app.routes import invoice_from_po, invoices
from shared.database.service import init_db, shutdown_db


settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    try:
        await db["invoices"].create_index([("requirement_id", 1), ("created_at", -1)])
    except Exception:
        logger.exception("Could not prepare invoice indexes")
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Invoice Service", version="1.0.0", lifespan=lifespan)
app.include_router(invoices.router, prefix="/api/v1/invoices", tags=["invoices"])
app.include_router(
    invoice_from_po.router,
    prefix="/api/v1/purchase-orders",
    tags=["invoice-from-po"],
)


@app.get("/health")
async def health():
    return {"status": "ok", "service": "invoice-service"}
