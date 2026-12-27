from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.routes import subscriptions
from shared.database.service import init_db, shutdown_db

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    await db["client_subscriptions"].create_index("razorpay_order_id", unique=True)
    await db["client_portal_webhook_events"].create_index("event_id", unique=True, sparse=True)
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="Client Billing Service", version="1.0.0", lifespan=lifespan)
app.include_router(subscriptions.router, prefix="/api/v1/client-subscriptions", tags=["client-subscriptions"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
