"""Independent runtime entry points for domains migrating out of trainer-service.

The domain APIs reuse the established request handlers and database contract while
they are moved behind their own Compose containers and gateway upstreams. The
legacy trainer API remains available for internal callers during this migration.
"""
from contextlib import asynccontextmanager
import asyncio
import os
import logging
from contextlib import suppress

from fastapi import APIRouter, FastAPI

from app.config import get_settings
from app.routes import (
    invoices,
    interview_reminders,
    learning_portal,
    purchase_orders,
    toc,
    toc_extended,
    travel_booking,
)
from shared.database.service import init_db, shutdown_db


settings = get_settings()
logger = logging.getLogger(__name__)
kind = os.getenv("DOMAIN_SERVICE_KIND", "").strip().lower()
LAB_COST_PATHS = ("/lab-cost/",)


def _select_routes(source: APIRouter, predicate) -> APIRouter:
    selected = APIRouter()
    selected.routes.extend(route for route in source.routes if predicate(route.path))
    return selected


def _is_lab_cost(path: str) -> bool:
    return path.startswith(LAB_COST_PATHS) or path in {
        "/generate-lab-cost",
        "/ai-pricing/evidence",
    }


async def _prepare_domain_indexes(db):
    """Create the high-value indexes needed by the separately running domains."""
    indexes = {
        "curriculum": [
            ("toc_generations", [("toc_reuse_key", 1), ("generation_mode", 1), ("toc.quality.status", 1), ("created_at", -1)], {}),
        ],
        "learning": [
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
            ("learning_assessment_jobs", [("status", 1), ("next_attempt_at", 1), ("created_at", 1)], {}),
            ("learning_assessment_jobs", [("status", 1), ("created_at", 1)], {}),
            ("learning_assessment_jobs", [("submission_id", 1), ("status", 1)], {}),
            ("learning_documents", [("document_id", 1)], {"unique": True}),
            ("learning_documents", [("course_id", 1), ("created_at", -1)], {}),
        ],
        "interview": [
            ("interview_reminders", [("reminder_id", 1)], {}),
            ("interview_reminders", [("interview_at", 1)], {}),
            ("interview_meeting_notes", [("schedule_key", 1), ("created_at", -1)], {}),
        ],
        "travel": [
            ("travel_booking_tasks", [("booking_task_id", 1)], {"unique": True}),
            ("travel_booking_tasks", [("status", 1), ("updated_at", -1)], {}),
            ("travel_booking_tasks", [("requirement_id", 1), ("trainer_id", 1), ("status", 1)], {}),
        ],
        "purchase-order": [
            ("purchase_orders", [("requirement_id", 1), ("created_at", -1)], {}),
        ],
        "invoice": [
            ("invoices", [("requirement_id", 1), ("created_at", -1)], {}),
        ],
    }
    for collection, keys, options in indexes.get(kind, []):
        try:
            await db[collection].create_index(keys, **options)
        except Exception:
            logger.exception("Could not prepare %s index for %s", collection, kind)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    await _prepare_domain_indexes(db)
    workers = []
    if kind == "learning":
        try:
            count = max(1, min(int(os.getenv("ASSESSMENT_CODING_WORKERS", "2")), 8))
        except ValueError:
            count = 2
        workers = [
            asyncio.create_task(learning_portal.coding_evaluation_worker(db, f"learning-service-{index}"))
            for index in range(count)
        ]
    try:
        yield
    finally:
        for task in workers:
            task.cancel()
        for task in workers:
            with suppress(asyncio.CancelledError):
                await task
        await shutdown_db()


app = FastAPI(
    title=f"TrainerSync {kind.replace('-', ' ').title()} Service",
    version="1.0.0",
    lifespan=lifespan,
)

if kind == "curriculum":
    app.include_router(toc.router, prefix="/api/v1/toc", tags=["toc"])
    app.include_router(
        _select_routes(toc_extended.router, lambda path: not _is_lab_cost(path)),
        prefix="/api/v1/toc",
        tags=["toc-extended"],
    )
elif kind == "lab-cost":
    app.include_router(
        _select_routes(toc_extended.router, _is_lab_cost),
        prefix="/api/v1/toc",
        tags=["lab-cost"],
    )
elif kind == "purchase-order":
    app.include_router(
        _select_routes(purchase_orders.router, lambda path: not path.endswith("/generate-invoice")),
        prefix="/api/v1/purchase-orders",
        tags=["purchase-orders"],
    )
elif kind == "invoice":
    app.include_router(invoices.router, prefix="/api/v1/invoices", tags=["invoices"])
    # Invoice creation from an approved client PO is owned by this runtime,
    # while preserving the existing public compatibility URL.
    app.include_router(
        _select_routes(purchase_orders.router, lambda path: path.endswith("/generate-invoice")),
        prefix="/api/v1/purchase-orders",
        tags=["invoice-from-po"],
    )
elif kind == "learning":
    app.include_router(learning_portal.router, prefix="/api/v1/trainers", tags=["learning"])
elif kind == "interview":
    app.include_router(interview_reminders.router, prefix="/api/v1/interview-reminders", tags=["interviews"])
    app.include_router(
        interview_reminders.schedules_router,
        prefix="/api/v1/interview-schedules",
        tags=["interview-schedules"],
    )
elif kind == "travel":
    app.include_router(travel_booking.router, prefix="/api/v1/travel", tags=["travel"])
else:
    raise RuntimeError(
        "DOMAIN_SERVICE_KIND must be curriculum, lab-cost, purchase-order, invoice, learning, interview or travel"
    )


@app.get("/health")
async def health():
    return {"status": "ok", "service": f"{kind}-service"}
