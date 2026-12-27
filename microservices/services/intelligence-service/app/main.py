from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from shared.database.service import init_db as connect_service_db, shutdown_db
from app.routes import (
    categorisation,
    client_intelligence,
    contact_finder,
    free_search,
    ai,
    assistant,
    internal,
)

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await connect_service_db(settings)
    try:
        yield
    finally:
        await shutdown_db()


app = FastAPI(
    title="Intelligence Service",
    description="AI categorisation, client intelligence, contact finder, leads, assistant chat",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(categorisation.router,       prefix="/api/v1/intelligence",              tags=["categorisation"])
app.include_router(client_intelligence.router,  prefix="/api/v1/intelligence",              tags=["client-intelligence"])
app.include_router(contact_finder.router,       prefix="/api/v1/contact-finder",            tags=["contact-finder"])
app.include_router(free_search.router,          prefix="/api/v1/intelligence/trainers",     tags=["free-search"])
app.include_router(ai.router,                   prefix="/api/v1/ai",                        tags=["ai"])
app.include_router(assistant.router,            prefix="/api/v1/assistant",                 tags=["assistant"])
app.include_router(internal.router,             prefix="/api/v1/internal",                  tags=["internal"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
