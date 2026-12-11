"""Shared Motor (async MongoDB) connection helper.

Every microservice calls connect_database() at startup and get_database() via
its FastAPI Depends chain.  The module-level _db variable is intentionally
process-local — each container has its own connection pool.
"""
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from typing import Optional
from urllib.parse import urlsplit
import os
import logging

logger = logging.getLogger(__name__)

_client: Optional[AsyncIOMotorClient] = None
_db: Optional[AsyncIOMotorDatabase] = None
_named_databases: dict[str, tuple[AsyncIOMotorClient, AsyncIOMotorDatabase]] = {}


def _require_atlas_uri(mongodb_url: str) -> str:
    parsed = urlsplit((mongodb_url or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"mongodb+srv", "mongodb"} or not host:
        raise ValueError("Set MONGODB_URL to a valid MongoDB connection string.")
    if os.getenv("ENVIRONMENT", "").strip().lower() == "production" and (
        parsed.scheme != "mongodb+srv" or not host.endswith(".mongodb.net")
    ):
        raise ValueError(
            "MongoDB Atlas is required. Set MONGODB_URL to an Atlas connection string "
            "whose host ends with .mongodb.net."
        )
    return host


async def connect_database(mongodb_url: str, db_name: str) -> AsyncIOMotorDatabase:
    global _client, _db
    host = _require_atlas_uri(mongodb_url)
    _client = AsyncIOMotorClient(mongodb_url)
    _db = _client[db_name]
    # Verify connectivity
    await _client.admin.command("ping")
    logger.info("Connected to MongoDB host=%s db=%s", host, db_name)
    return _db


async def close_database() -> None:
    global _client, _db
    for client, _ in _named_databases.values():
        client.close()
    _named_databases.clear()
    if _client:
        _client.close()
        _client = None
        _db = None
        logger.info("MongoDB connection closed.")


async def get_database() -> AsyncIOMotorDatabase:
    if _db is None:
        raise RuntimeError(
            "Database not initialised — call connect_database() first."
        )
    return _db


async def connect_named_database(name: str, mongodb_url: str, db_name: str) -> AsyncIOMotorDatabase:
    """Connect an additional database without changing the service's default DB."""
    if name in _named_databases:
        return _named_databases[name][1]
    host = _require_atlas_uri(mongodb_url)
    client = AsyncIOMotorClient(mongodb_url)
    database = client[db_name]
    await client.admin.command("ping")
    _named_databases[name] = (client, database)
    logger.info("Connected to MongoDB named database name=%s host=%s db=%s", name, host, db_name)
    return database


async def get_named_database(name: str) -> AsyncIOMotorDatabase:
    entry = _named_databases.get(name)
    if entry is None:
        raise RuntimeError(f"Named database {name!r} is not initialised.")
    return entry[1]
