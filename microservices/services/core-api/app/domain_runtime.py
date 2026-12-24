"""Dedicated runtime for client and training requirement routes."""
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.config import get_settings
from app.routes import customers, requirements
from shared.database.service import init_db, shutdown_db


settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await init_db(settings)
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(title="TrainerSync Client Requirements Service", version="1.0.0", lifespan=lifespan)

app.include_router(customers.router, prefix="/api/v1/customers", tags=["customers"])
app.include_router(requirements.router, prefix="/api/v1/requirements", tags=["requirements"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": os.getenv("SERVICE_NAME", "client-requirements-service")}
