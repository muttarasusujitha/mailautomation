"""Service-level database helpers built on the shared MongoDB connection."""
from shared.database.connection import (
    close_database,
    connect_database,
    connect_named_database,
    get_database,
    get_named_database,
)


async def init_db(settings):
    database_name = str(settings.MONGODB_DB_NAME or "").strip()
    environment = str(getattr(settings, "ENVIRONMENT", "development") or "development").strip().lower()
    if environment == "production" and database_name.lower() == "trainersync":
        raise RuntimeError(
            f"{getattr(settings, 'SERVICE_NAME', 'service')} cannot connect to the legacy shared database in production; "
            "configure its verified service-specific database name"
        )
    if not database_name:
        raise RuntimeError(f"{getattr(settings, 'SERVICE_NAME', 'service')} requires MONGODB_DB_NAME")
    return await connect_database(settings.MONGODB_URL, database_name)


async def shutdown_db():
    await close_database()


async def get_db():
    return await get_database()


async def init_named_db(name, settings, mongodb_url, db_name):
    return await connect_named_database(name, mongodb_url or settings.MONGODB_URL, db_name)


async def get_named_db(name):
    return await get_named_database(name)
