from contextlib import asynccontextmanager, suppress
import asyncio
import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from shared.database.service import init_db as connect_service_db, shutdown_db
from app.routes import (
    trainers,
    resume_data, shortlists,
    finance_approvals, trainer_automation, profile_enhancements, trainer_membership,
)
from app.routes import trainer_portal

settings = get_settings()
logger = logging.getLogger(__name__)


async def _create_index(db, collection: str, keys, **kwargs) -> None:
    try:
        await db[collection].create_index(keys, background=True, **kwargs)
    except Exception as exc:
        logger.warning("Skipping index for %s %s: %s", collection, keys, exc)


async def _ensure_indexes(db) -> None:
    indexes = [
        ("trainers", [("trainer_id", 1)], {}),
        ("trainers", [("email", 1)], {"sparse": True}),
        ("trainers", [("domain", 1), ("status", 1)], {}),
        ("trainers", [("category", 1), ("status", 1)], {}),
        ("trainers", [("created_at", -1)], {}),
        ("trainer_profiles", [("owner_user_id", 1)], {"unique": True}),
        ("trainer_profiles", [("domains", 1), ("status", 1)], {}),
        ("trainer_profiles", [("updated_at", -1)], {}),
        ("trainer_memberships", [("razorpay_order_id", 1)], {"unique": True}),
        ("trainer_memberships", [("trainer_user_id", 1), ("created_at", -1)], {}),
        ("partner_opportunities", [("opportunity_id", 1)], {"unique": True}),
        ("partner_opportunities", [("status", 1), ("created_at", -1)], {}),
        ("trainer_opportunity_interests", [("user_id", 1), ("opportunity_id", 1)], {"unique": True}),
        ("trainer_opportunity_interests", [("opportunity_id", 1), ("created_at", -1)], {}),
        ("shortlists", [("requirement_id", 1)], {}),
        ("shortlists", [("top_trainers.trainer_id", 1)], {}),
        ("shortlists", [("updated_at", -1)], {}),
        ("trainer_date_reservations", [("trainer_id", 1), ("date", 1)], {}),
        ("profile_enhancements", [("requirement_id", 1), ("trainer_id", 1)], {"unique": True}),
    ]
    for collection, keys, options in indexes:
        await _create_index(db, collection, keys, **options)


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = await connect_service_db(settings)
    await _ensure_indexes(db)
    from app.handoff import handoff_retry_loop
    retry_task = asyncio.create_task(handoff_retry_loop(db))
    try:
        yield
    finally:
        retry_task.cancel()
        with suppress(asyncio.CancelledError):
            await retry_task
        await shutdown_db()


app = FastAPI(
    title="Trainer Service",
    description="Trainer profiles, resume review, shortlists, and finance approvals",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=[
        "Content-Disposition",
        "X-Lab-Cost-Quote-ID",
        "X-Lab-Cost-Quote-Valid-Until",
        "X-Lab-Cost-Pricing-Status",
        "X-Lab-Cost-Final-INR",
    ],
)

# Trainer profile ownership
app.include_router(trainers.router,           prefix="/api/v1/trainers",             tags=["trainers"])
app.include_router(trainer_portal.router,      prefix="/api/v1/trainers",             tags=["trainer-portal"])
app.include_router(trainer_automation.router, prefix="/api/v1/trainers",             tags=["trainer-automation"])
app.include_router(trainer_membership.router, prefix="/api/v1/trainer-membership", tags=["trainer-membership"])

# Resume pipeline
app.include_router(resume_data.router,        prefix="/api/v1/resume-data",          tags=["resume-data"])
app.include_router(profile_enhancements.router, prefix="/api/v1/profile-enhancements", tags=["profile-enhancements"])

# Slots + shortlists
app.include_router(shortlists.router,         prefix="/api/v1/shortlists",           tags=["shortlists"])

app.include_router(finance_approvals.router,  prefix="/api/v1/finance",              tags=["finance"])

# Voice AI recruiter assistant


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
