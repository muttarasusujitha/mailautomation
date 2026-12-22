from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from shared.database.service import init_db as connect_service_db, shutdown_db
from shared.trainer_availability import company_identity
from app.routes import (
    customers,
    requirements,
    journeys,
    automations,
    stats,
    logs,
    dashboard,
    client_pipeline,
    database,
    agent_orchestrator,
    client_portal,
    trainer_membership,
    review_queue,
)

settings = get_settings()
logger = logging.getLogger(__name__)


async def _create_index(db, collection: str, keys, **kwargs) -> None:
    try:
        await db[collection].create_index(keys, background=True, **kwargs)
    except Exception as exc:
        logger.warning("Skipping index for %s %s: %s", collection, keys, exc)


async def _ensure_indexes(db) -> None:
    indexes = [
        ("requirements", [("requirement_id", 1)], {}),
        ("requirements", [("status", 1), ("created_at", -1)], {}),
        ("requirements", [("customer_id", 1), ("status", 1), ("created_at", -1)], {}),
        ("requirements", [("company_id", 1), ("created_at", -1)], {}),
        ("requirements", [("client_email", 1), ("status", 1), ("created_at", -1)], {}),
        ("requirements", [("technology_needed", 1), ("status", 1)], {}),
        ("requirements", [("domain", 1), ("status", 1)], {}),
        ("requirements", [("metadata.source_email_id", 1)], {"sparse": True}),
        ("client_subscriptions", [("razorpay_order_id", 1)], {"unique": True}),
        ("client_subscriptions", [("client_user_id", 1), ("created_at", -1)], {}),
        ("client_portal_webhook_events", [("event_id", 1)], {"unique": True}),
        ("trainer_memberships", [("razorpay_order_id", 1)], {"unique": True}),
        ("trainer_memberships", [("trainer_user_id", 1), ("created_at", -1)], {}),
        ("shortlists", [("requirement_id", 1)], {}),
        ("shortlists", [("updated_at", -1)], {}),
        ("trainer_date_reservations", [("trainer_id", 1), ("date", 1)], {}),
        ("email_logs", [("requirement_id", 1), ("created_at", -1)], {}),
        ("email_logs", [("direction", 1), ("status", 1), ("created_at", -1)], {}),
        ("client_emails", [("status", 1), ("created_at", -1)], {}),
        ("client_emails", [("requirement_id", 1), ("updated_at", -1)], {}),
        ("trainers", [("trainer_id", 1)], {}),
        ("trainers", [("created_at", -1)], {}),
        ("purchase_orders", [("requirement_id", 1), ("created_at", -1)], {}),
        ("invoices", [("requirement_id", 1), ("created_at", -1)], {}),
        ("whatsapp_logs", [("status", 1), ("created_at", -1)], {}),
        ("agent_decisions", [("created_at", -1)], {}),
        ("agent_decisions", [("agent_role", 1), ("created_at", -1)], {}),
        ("agent_decisions", [("orchestration_id", 1), ("created_at", -1)], {"sparse": True}),
        ("agent_decisions", [("entity_type", 1), ("entity_id", 1)], {}),
        ("agent_decisions", [("requires_human", 1), ("created_at", -1)], {}),
    ]
    for collection, keys, options in indexes:
        await _create_index(db, collection, keys, **options)

    cursor = db["requirements"].find(
        {"company_id": {"$exists": False}},
        {"_id": 1, "client_company": 1, "client_name": 1, "client_email": 1},
    ).batch_size(500)
    async for requirement in cursor:
        email = str(requirement.get("client_email") or "").strip()
        company = str(requirement.get("client_company") or "").strip()
        await db["requirements"].update_one(
            {"_id": requirement["_id"], "company_id": {"$exists": False}},
            {"$set": {
                "company_id": company_identity(company, email),
                "client_contact_name": str(requirement.get("client_name") or "").strip(),
                "client_contact_email": email.lower(),
            }},
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = await connect_service_db(settings)
    await _ensure_indexes(db)
    yield
    await shutdown_db()


app = FastAPI(
    title="Core API Service",
    description="Customers, Requirements, Journeys, Automations, Dashboard, Client Pipeline",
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

app.include_router(customers.router,       prefix="/api/v1/customers",       tags=["customers"])
app.include_router(requirements.router,    prefix="/api/v1/requirements",    tags=["requirements"])
app.include_router(client_portal.router,   prefix="/api/v1/client-portal",   tags=["client-portal"])
app.include_router(trainer_membership.router, prefix="/api/v1/trainer-membership", tags=["trainer-membership"])
app.include_router(client_portal.webhook_router, prefix="/api/v1/webhooks", tags=["payment-webhooks"])
app.include_router(journeys.router,        prefix="/api/v1/journeys",        tags=["journeys"])
app.include_router(automations.router,     prefix="/api/v1/automations",     tags=["automations"])
app.include_router(stats.router,           prefix="/api/v1/stats",           tags=["stats"])
app.include_router(logs.router,            prefix="/api/v1/logs",            tags=["logs"])
app.include_router(dashboard.router,       prefix="/api/v1/dashboard",       tags=["dashboard"])
app.include_router(client_pipeline.router, prefix="/api/v1/client-pipeline", tags=["client-pipeline"])
app.include_router(database.router,        prefix="/api/v1/database",        tags=["database"])
app.include_router(agent_orchestrator.router, prefix="/api/v1/agent-orchestrator", tags=["agent-orchestrator"])
app.include_router(review_queue.router)


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.SERVICE_NAME}
