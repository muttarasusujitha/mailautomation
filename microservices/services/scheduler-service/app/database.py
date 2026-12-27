"""Synchronous Motor wrapper used by Celery tasks (runs outside async context)."""
import asyncio
from functools import lru_cache
from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from app.config import get_settings
from shared.database.connection import _require_atlas_uri

settings = get_settings()


@lru_cache(maxsize=1)
def _get_client() -> AsyncIOMotorClient:
    _require_atlas_uri(settings.MONGODB_URL)
    return AsyncIOMotorClient(settings.MONGODB_URL)


def get_db() -> AsyncIOMotorDatabase:
    return _get_client()[settings.MONGODB_DB_NAME]


def run_async(coro):
    """Run a coroutine from a synchronous Celery task.

    Only the loop lookup may fall back; errors raised by the job propagate
    unchanged and the coroutine is never run twice.
    """
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        # No current event loop in this thread.
        loop = None
    if loop is None or loop.is_closed():
        # Keep one loop per thread so the cached Motor client stays usable.
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
    if loop.is_running():
        import concurrent.futures
        with concurrent.futures.ThreadPoolExecutor() as pool:
            future = pool.submit(asyncio.run, coro)
            return future.result()
    return loop.run_until_complete(coro)
