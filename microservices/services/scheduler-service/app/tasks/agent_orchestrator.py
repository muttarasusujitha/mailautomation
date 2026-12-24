"""Dispatch one bounded run to each independently deployed agent worker."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
import uuid

import httpx
import redis

from app.celery_app import celery_app
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# Each worker call is bounded by the HTTP timeout, so a run normally finishes
# well inside the 5-minute beat. The lock expires before the next beat even if
# the Celery worker dies without releasing it.
AGENT_HTTP_TIMEOUT = httpx.Timeout(90.0, connect=10.0)
RUN_LOCK_NAME = "lock:agent-orchestrator:run"
RUN_LOCK_SECONDS = 280


def _run_agent(agent_role: str, service_url: str, limit: int, dry_run: bool, orchestration_id: str):
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise RuntimeError("INTERNAL_SERVICE_TOKEN is required to dispatch agent workers")
    url = f"{service_url.rstrip('/')}/api/v1/agent-orchestrator/agents/{agent_role}/run"
    response = httpx.post(
        url,
        params={"limit": limit, "dry_run": dry_run, "orchestration_id": orchestration_id},
        headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
        timeout=AGENT_HTTP_TIMEOUT,
    )
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict) or result.get("orchestration_id") != orchestration_id:
        raise RuntimeError(f"{agent_role} returned a missing or mismatched orchestration ID")
    return result


def _acquire_run_lock():
    """Return a held Redis lock, or None when another run still holds it."""
    lock = redis.Redis.from_url(settings.REDIS_URL).lock(
        RUN_LOCK_NAME, timeout=RUN_LOCK_SECONDS, blocking=False,
    )
    return lock if lock.acquire() else None


def _dispatch_through_workflow_service(limit: int, dry_run: bool, orchestration_id: str):
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise RuntimeError("INTERNAL_SERVICE_TOKEN is required to call the workflow orchestrator")
    url = f"{settings.WORKFLOW_ORCHESTRATOR_URL.rstrip('/')}/api/v1/workflows/dispatch-agents"
    response = httpx.post(
        url,
        json={"limit": limit, "dry_run": dry_run, "orchestration_id": orchestration_id},
        headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
        timeout=httpx.Timeout(110.0, connect=10.0),
    )
    response.raise_for_status()
    result = response.json()
    if not isinstance(result, dict) or result.get("orchestration_id") != orchestration_id:
        raise RuntimeError("Workflow orchestrator returned a missing or mismatched orchestration ID")
    return result


@celery_app.task(name="app.tasks.agent_orchestrator.run_agent_orchestrator")
def run_agent_orchestrator(dry_run: bool = False, limit: int = 25):
    """Run every role in its own worker process and combine the summaries.

    A failed role is not retried here: the next scheduled run retries it, and
    the roles that succeeded are not run a second time.
    """
    lock = _acquire_run_lock()
    if lock is None:
        logger.warning("Agent orchestrator run skipped: the previous run is still in progress")
        return {"success": True, "skipped": True, "reason": "previous_run_in_progress"}
    try:
        orchestration_id = "ORC-" + uuid.uuid4().hex[:12].upper()
        workflow_url = getattr(settings, "WORKFLOW_ORCHESTRATOR_URL", "")
        if workflow_url:
            return _dispatch_through_workflow_service(limit, dry_run, orchestration_id)
        results = {}
        failures = {}
        with ThreadPoolExecutor(max_workers=len(settings.agent_services)) as pool:
            jobs = {
                pool.submit(_run_agent, role, url, limit, dry_run, orchestration_id): role
                for role, url in settings.agent_services.items()
            }
            for future in as_completed(jobs):
                role = jobs[future]
                try:
                    results[role] = future.result()
                except Exception as exc:
                    failures[role] = str(exc)[:500]
    finally:
        try:
            lock.release()
        except Exception:
            logger.warning("Agent orchestrator lock expired before release")

    if failures:
        logger.error("Agent worker failures (retried by the next scheduled run): %s", sorted(failures))

    totals = {
        key: sum(int(result.get(key, 0) or 0) for result in results.values())
        for key in (
            "created", "previewed", "would_execute", "executed",
            "execution_failed", "pending_payment_approval",
        )
    }
    logger.info(
        "Independent agent workers: orchestration_id=%s dry_run=%s roles=%s created=%s previewed=%s executed=%s failed=%s payment_approval=%s",
        orchestration_id,
        dry_run,
        len(results),
        totals["created"],
        totals["previewed"],
        totals["executed"],
        totals["execution_failed"],
        totals["pending_payment_approval"],
    )
    return {
        "success": not failures,
        "orchestration_id": orchestration_id,
        "dry_run": dry_run,
        "roles_run": len(results),
        **totals,
        "agents": results,
        "failures": failures,
    }
