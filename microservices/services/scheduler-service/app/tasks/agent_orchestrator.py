"""Dispatch one bounded run to each independently deployed agent worker."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import logging

import httpx

from app.celery_app import celery_app
from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()


def _run_agent(agent_role: str, service_url: str, limit: int, dry_run: bool):
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise RuntimeError("INTERNAL_SERVICE_TOKEN is required to dispatch agent workers")
    url = f"{service_url.rstrip('/')}/api/v1/agent-orchestrator/agents/{agent_role}/run"
    response = httpx.post(
        url,
        params={"limit": limit, "dry_run": dry_run},
        headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
        timeout=90,
    )
    response.raise_for_status()
    return response.json()


@celery_app.task(name="app.tasks.agent_orchestrator.run_agent_orchestrator", bind=True, max_retries=3)
def run_agent_orchestrator(self, dry_run: bool = False, limit: int = 25):
    """Run every role in its own worker process and combine the summaries."""
    results = {}
    failures = {}
    with ThreadPoolExecutor(max_workers=len(settings.agent_services)) as pool:
        jobs = {
            pool.submit(_run_agent, role, url, limit, dry_run): role
            for role, url in settings.agent_services.items()
        }
        for future in as_completed(jobs):
            role = jobs[future]
            try:
                results[role] = future.result()
            except Exception as exc:
                failures[role] = str(exc)[:500]

    if failures:
        logger.error("Agent worker failures: %s", sorted(failures))
        raise self.retry(exc=RuntimeError(f"Agent worker failures: {sorted(failures)}"), countdown=60)

    totals = {
        key: sum(int(result.get(key, 0) or 0) for result in results.values())
        for key in (
            "created", "previewed", "would_execute", "executed",
            "execution_failed", "pending_payment_approval",
        )
    }
    logger.info(
        "Independent agent workers: dry_run=%s roles=%s created=%s previewed=%s executed=%s failed=%s payment_approval=%s",
        dry_run,
        len(results),
        totals["created"],
        totals["previewed"],
        totals["executed"],
        totals["execution_failed"],
        totals["pending_payment_approval"],
    )
    return {
        "success": True,
        "dry_run": dry_run,
        "roles_run": len(results),
        **totals,
        "agents": results,
    }
