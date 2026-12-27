"""Auth-owned persistence, separate from the shared operational database."""
from shared.database.service import get_named_db, init_named_db
from app.config import get_settings

AUTH_DATABASE = "auth"


async def init_auth_db():
    settings = get_settings()
    if not settings.AUTH_MONGODB_URL:
        raise RuntimeError("AUTH_MONGODB_URL is required; auth-service must not fall back to the shared operational database")
    return await init_named_db(
        AUTH_DATABASE,
        settings,
        settings.AUTH_MONGODB_URL,
        settings.AUTH_MONGODB_DB_NAME,
    )


async def get_auth_db():
    return await get_named_db(AUTH_DATABASE)
