"""Dedicated LinkedIn search, account session and collection API runtime."""
import asyncio
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.routes import client_leads, free_search, lead_agent, lead_bot, lead_find, linkedin_leads, trainer_profile_leads
from app.routes import internal as internal_leads
from shared.database.service import get_db, init_db, shutdown_db


settings = get_settings()
logger = logging.getLogger(__name__)


def _ignore_closed_browser_noise(loop, context):
    exc = context.get("exception")
    if type(exc).__name__ == "TargetClosedError":
        return
    loop.default_exception_handler(context)


async def _create_lead_indexes(db):
    try:
        await db["client_leads"].create_index(
            "post_key", unique=True, partialFilterExpression={"post_key": {"$type": "string"}}
        )
        await db["trainer_profile_leads"].create_index(
            "profile_key", unique=True, partialFilterExpression={"profile_key": {"$type": "string"}}
        )
        await db["lead_search_runs"].create_index([("started_at", -1)])
    except Exception:
        logger.exception("LinkedIn lead indexes could not be fully prepared")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    asyncio.get_running_loop().set_exception_handler(_ignore_closed_browser_noise)
    await init_db(settings)
    await _create_lead_indexes(await get_db())
    bot_task = asyncio.create_task(lead_bot.run_loop())
    try:
        yield
    finally:
        bot_task.cancel()
        with suppress(asyncio.CancelledError):
            await bot_task
        await shutdown_db()


app = FastAPI(title="TrainerSync LinkedIn Service", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(linkedin_leads.router, prefix="/api/v1/linkedin-leads", tags=["linkedin-leads"])
app.include_router(lead_find.router, prefix="/api/v1/linkedin-leads", tags=["linkedin-leads"])
# The lead-agent token is checked by these routes; no staff session is needed at the gateway.
app.include_router(lead_agent.router, prefix="/api/v1/linkedin-leads", tags=["lead-agent"])
app.include_router(lead_bot.router, prefix="/api/v1/linkedin-leads/bot", tags=["lead-bot"])
app.include_router(client_leads.router, prefix="/api/v1/client-leads", tags=["client-leads"])
app.include_router(internal_leads.router, tags=["linkedin-internal"])
app.include_router(trainer_profile_leads.router, prefix="/api/v1/trainer-profile-leads", tags=["trainer-profile-leads"])
app.include_router(free_search.router, prefix="/api/v1/intelligence/trainers", tags=["trainer-search-compat"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": "linkedin-service"}
