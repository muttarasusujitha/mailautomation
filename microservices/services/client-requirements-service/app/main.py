import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.routes import customers, requirements
from app.config import get_settings
from shared.database.service import init_db, shutdown_db
from shared.trainer_availability import company_identity


settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db = await init_db(settings)
    await db.requirements.create_index("requirement_id")
    await db.requirements.create_index([("status", 1), ("created_at", -1)])
    await db.requirements.create_index([("customer_id", 1), ("status", 1), ("created_at", -1)])
    await db.requirements.create_index([("company_id", 1), ("created_at", -1)])
    await db.requirements.create_index([("client_email", 1), ("status", 1), ("created_at", -1)])
    await db.requirements.create_index([("technology_needed", 1), ("status", 1)])
    await db.requirements.create_index([("domain", 1), ("status", 1)])
    await db.requirements.create_index("metadata.source_email_id", sparse=True)
    await db.requirements.create_index([("client_email", 1), ("updated_at", -1), ("created_at", -1)])
    await db.customers.create_index("customer_id")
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
