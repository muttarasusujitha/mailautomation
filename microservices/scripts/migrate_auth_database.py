"""Copy auth-owned collections before moving auth-service to its own database.

Run from the `microservices/` directory with the auth environment loaded and
auth writes paused. The command refuses to overwrite a non-empty target DB.
"""
import asyncio
import sys
from pathlib import Path

from motor.motor_asyncio import AsyncIOMotorClient

MICROSERVICES_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MICROSERVICES_ROOT / "services" / "auth-service"))
sys.path.insert(0, str(MICROSERVICES_ROOT))
from app.config import get_settings

settings = get_settings()


COLLECTIONS = ("auth_users", "auth_sessions", "auth_rate_limits", "auth_oauth_states")


async def migrate() -> None:
    source_client = AsyncIOMotorClient(settings.MONGODB_URL, serverSelectionTimeoutMS=10000)
    target_client = AsyncIOMotorClient(settings.AUTH_MONGODB_URL or settings.MONGODB_URL, serverSelectionTimeoutMS=10000)
    try:
        source = source_client[settings.MONGODB_DB_NAME]
        target = target_client[settings.AUTH_MONGODB_DB_NAME]
        await source_client.admin.command("ping")
        await target_client.admin.command("ping")
        target_names = await target.list_collection_names()
        occupied = [name for name in COLLECTIONS if name in target_names and await target[name].estimated_document_count()]
        if occupied:
            raise SystemExit(f"Refusing to overwrite existing target collections: {', '.join(occupied)}")

        for name in COLLECTIONS:
            cursor = source[name].find({})
            copied = 0
            async for document in cursor:
                await target[name].replace_one({"_id": document["_id"]}, document, upsert=True)
                copied += 1
            print(f"{name}: copied {copied} records")

        await target["auth_users"].create_index("email_normalized", unique=True, sparse=True)
        await target["auth_users"].create_index("user_id", unique=True, sparse=True)
        for name in ("auth_sessions", "auth_rate_limits", "auth_oauth_states"):
            await target[name].create_index("expires_at", expireAfterSeconds=0)
        print(f"Auth data copied from {settings.MONGODB_DB_NAME} to {settings.AUTH_MONGODB_DB_NAME}.")
    finally:
        source_client.close()
        target_client.close()


if __name__ == "__main__":
    asyncio.run(migrate())
