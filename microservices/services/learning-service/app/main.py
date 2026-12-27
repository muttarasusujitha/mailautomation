import asyncio
import logging
import os
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from app.config import get_settings
from app.routes import learning_portal
from shared.database.service import init_db, shutdown_db


settings = get_settings()
logger = logging.getLogger(__name__)


async def _prepare_indexes(db):
    indexes = [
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
    ]
    for collection, keys, options in indexes:
        try:
            await db[collection].create_index(keys, **options)
        except Exception:
            logger.exception("Could not prepare LMS index for %s", collection)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    await _prepare_indexes(db)
    try:
        worker_count = max(1, min(int(os.getenv("ASSESSMENT_CODING_WORKERS", "2")), 8))
    except ValueError:
        worker_count = 2
    workers = [
        asyncio.create_task(learning_portal.coding_evaluation_worker(db, f"learning-service-{index}"))
        for index in range(worker_count)
    ]
    try:
        yield
    finally:
        for worker in workers:
            worker.cancel()
        for worker in workers:
            with suppress(asyncio.CancelledError):
                await worker
        await shutdown_db()


app = FastAPI(title="TrainerSync Learning Service", version="1.0.0", lifespan=lifespan)
app.include_router(learning_portal.router, prefix="/api/v1/trainers", tags=["learning"])


@app.get("/health")
async def health():
    return {"status": "ok", "service": "learning-service"}
