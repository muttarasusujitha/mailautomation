from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routes import (
    stats,
    logs,
    dashboard,
    client_pipeline,
    client_portal,
)

settings = get_settings()


app = FastAPI(
    title="Core API Service",
    description="API composition for dashboard, client pipeline and client portal",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(client_portal.router,   prefix="/api/v1/client-portal",   tags=["client-portal"])
app.include_router(client_portal.webhook_router, prefix="/api/v1/webhooks", tags=["payment-webhooks"])
app.include_router(stats.router,           prefix="/api/v1/stats",           tags=["stats"])
app.include_router(logs.router,            prefix="/api/v1/logs",            tags=["logs"])
app.include_router(dashboard.router,       prefix="/api/v1/dashboard",       tags=["dashboard"])
app.include_router(client_pipeline.router, prefix="/api/v1/client-pipeline", tags=["client-pipeline"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
