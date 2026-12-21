from contextlib import asynccontextmanager, suppress
import asyncio
import logging
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from shared.database.service import init_db as connect_service_db, shutdown_db
from app.routes import (
    trainers, matching, slots, toc,
    resume_data, resume_uploads, shortlists,
    interview_reminders, purchase_orders, invoices, finance_approvals,
    toc_extended, trainer_automation, voice_ai, profile_enhancements,
    travel_booking,
)
from app.routes import trainer_portal
from app.routes import learning_portal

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
        ("partner_opportunities", [("opportunity_id", 1)], {"unique": True}),
        ("partner_opportunities", [("status", 1), ("created_at", -1)], {}),
        ("trainer_opportunity_interests", [("user_id", 1), ("opportunity_id", 1)], {"unique": True}),
        ("trainer_opportunity_interests", [("opportunity_id", 1), ("created_at", -1)], {}),
        ("requirements", [("requirement_id", 1)], {}),
        ("requirements", [("company_id", 1), ("created_at", -1)], {}),
        ("requirements", [("technology_needed", 1), ("status", 1)], {}),
        ("requirements", [("domain", 1), ("status", 1)], {}),
        ("toc_generations", [("toc_reuse_key", 1), ("generation_mode", 1), ("toc.quality.status", 1), ("created_at", -1)], {}),
        ("shortlists", [("requirement_id", 1)], {}),
        ("shortlists", [("top_trainers.trainer_id", 1)], {}),
        ("shortlists", [("updated_at", -1)], {}),
        ("trainer_date_reservations", [("trainer_id", 1), ("date", 1)], {}),
        ("email_logs", [("trainer_id", 1), ("created_at", -1)], {}),
        ("email_logs", [("requirement_id", 1), ("trainer_id", 1), ("mail_type", 1), ("created_at", -1)], {}),
        ("email_logs", [("direction", 1), ("status", 1), ("mail_type", 1), ("created_at", -1)], {}),
        ("trainer_slots", [("trainer_id", 1), ("created_at", -1)], {}),
        ("resume_uploads", [("trainer_id", 1), ("created_at", -1)], {}),
        ("profile_enhancements", [("requirement_id", 1), ("trainer_id", 1)], {"unique": True}),
        ("interview_meeting_notes", [("schedule_key", 1), ("created_at", -1)], {}),
        ("purchase_orders", [("requirement_id", 1), ("created_at", -1)], {}),
        ("invoices", [("requirement_id", 1), ("created_at", -1)], {}),
        # Supports the finance queue and the Travel Bookings operations view.
        ("travel_booking_tasks", [("booking_task_id", 1)], {"unique": True}),
        ("travel_booking_tasks", [("status", 1), ("updated_at", -1)], {}),
        ("travel_booking_tasks", [("requirement_id", 1), ("trainer_id", 1), ("status", 1)], {}),
        ("learning_courses", [("course_id", 1)], {"unique": True}),
        ("learning_courses", [("trainer_user_id", 1), ("updated_at", -1)], {}),
        ("learning_learners", [("course_id", 1), ("email", 1)], {"unique": True}),
        ("learning_assessments", [("assessment_id", 1)], {"unique": True}),
        ("learning_assessments", [("course_id", 1), ("created_at", -1)], {}),
        ("learning_submissions", [("submission_id", 1)], {"unique": True}),
        ("learning_submissions", [("course_id", 1), ("submitted_at", -1)], {}),
        ("learning_submissions", [("course_id", 1), ("assessment_id", 1), ("learner_id", 1), ("source_report_hash", 1)], {"sparse": True}),
        ("learning_submissions", [("assessment_id", 1), ("learner_id", 1), ("attempt_number", 1)], {"unique": True}),
        ("learning_assessment_status", [("course_id", 1), ("assessment_id", 1), ("learner_id", 1)], {"unique": True}),
        ("learning_attempt_counters", [("assessment_id", 1), ("learner_id", 1)], {"unique": True}),
        ("learning_assessment_jobs", [("job_id", 1)], {"unique": True}),
        ("learning_assessment_jobs", [("status", 1), ("created_at", 1)], {}),
        ("learning_assessment_jobs", [("status", 1), ("next_attempt_at", 1), ("created_at", 1)], {}),
        ("learning_assessment_jobs", [("submission_id", 1), ("status", 1)], {}),
        ("learning_documents", [("document_id", 1)], {"unique": True}),
        ("learning_documents", [("course_id", 1), ("created_at", -1)], {}),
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
        coding_worker_count = max(1, min(int(os.getenv("ASSESSMENT_CODING_WORKERS",
            os.getenv("ASSESSMENT_CAPSTONE_WORKERS", "2"))), 8))
    except ValueError:
        coding_worker_count = 2
    coding_workers = [asyncio.create_task(learning_portal.coding_evaluation_worker(db, f"trainer-service-{index}"))
                      for index in range(coding_worker_count)]
    try:
        yield
    finally:
        retry_task.cancel()
        for task in coding_workers:
            task.cancel()
        with suppress(asyncio.CancelledError):
            await retry_task
        for task in coding_workers:
            with suppress(asyncio.CancelledError):
                await task
        await shutdown_db()


app = FastAPI(
    title="Trainer Service",
    description="Trainer CRUD, pipeline, resume, shortlists, slots, TOC, POs, invoices",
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

# Core trainer CRUD + matching
app.include_router(trainers.router,           prefix="/api/v1/trainers",             tags=["trainers"])
app.include_router(trainer_portal.router,      prefix="/api/v1/trainers",             tags=["trainer-portal"])
app.include_router(learning_portal.router,     prefix="/api/v1/trainers",             tags=["trainer-learning-portal"])
app.include_router(matching.router,           prefix="/api/v1/trainers",             tags=["matching"])
app.include_router(trainer_automation.router, prefix="/api/v1/trainers",             tags=["trainer-automation"])

# Resume pipeline
app.include_router(resume_uploads.router,     prefix="/api/v1/resume-uploads",       tags=["resume-uploads"])
app.include_router(resume_data.router,        prefix="/api/v1/resume-data",          tags=["resume-data"])
app.include_router(profile_enhancements.router, prefix="/api/v1/profile-enhancements", tags=["profile-enhancements"])

# Slots + shortlists
app.include_router(slots.router,              prefix="/api/v1/trainer-slots",        tags=["slots"])
app.include_router(shortlists.router,         prefix="/api/v1/shortlists",           tags=["shortlists"])

# Interview reminders
app.include_router(interview_reminders.router, prefix="/api/v1/interview-reminders", tags=["interview-reminders"])
app.include_router(interview_reminders.schedules_router, prefix="/api/v1/interview-schedules", tags=["interview-schedules"])

# TOC
app.include_router(toc.router,                prefix="/api/v1/toc",                  tags=["toc"])
app.include_router(toc_extended.router,       prefix="/api/v1/toc",                  tags=["toc-extended"])

# Purchase orders + invoices
app.include_router(purchase_orders.router,    prefix="/api/v1/purchase-orders",      tags=["purchase-orders"])
app.include_router(invoices.router,           prefix="/api/v1/invoices",             tags=["invoices"])
app.include_router(finance_approvals.router,  prefix="/api/v1/finance",              tags=["finance"])

# Voice AI recruiter assistant
app.include_router(voice_ai.router,           prefix="/api/v1/voice-ai",             tags=["voice-ai"])

# Travel booking with PhonePe payment
app.include_router(travel_booking.router,     prefix="/api/v1/travel",               tags=["travel-booking"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
