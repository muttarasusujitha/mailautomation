"""Private decision-state API used by role-scoped agent workers."""
from datetime import datetime, timedelta, timezone
import hmac
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.config import get_settings
from shared.agent_runtime import AgentDecisionCreate, EXECUTION_LEASE_MINUTES, _log_decision
from shared.database.service import get_db

router = APIRouter(prefix="/internal/worker-state", tags=["agent-worker-state"])
_PATCH_ROOTS = {
    "action_execution", "execution_finished_at", "execution_started_at", "exception_agent",
    "last_error", "metadata", "next_retry_at", "orchestration_id", "retry_after",
    "status", "updated_at",
}


def _authorize(token: str | None) -> None:
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(401, "Valid internal service token required")


def _restore_datetimes(value: Any, key: str = "") -> Any:
    if isinstance(value, dict):
        return {name: _restore_datetimes(item, name) for name, item in value.items()}
    if isinstance(value, list):
        return [_restore_datetimes(item, key) for item in value]
    if isinstance(value, str) and (key.endswith("_at") or key.endswith("_after")):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return value
    return value


@router.post("/decisions/plan")
async def plan_decision(
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _authorize(x_internal_service_token)
    try:
        decision = AgentDecisionCreate.model_validate(payload.get("decision"))
    except Exception as exc:
        raise HTTPException(422, "Invalid agent decision payload") from exc
    result = await _log_decision(
        db,
        decision,
        deduplicate=bool(payload.get("deduplicate")),
        orchestration_id=str(payload.get("orchestration_id") or "") or None,
    )
    return {"decision": jsonable_encoder(result)}


@router.post("/decisions/{decision_id}/claim")
async def claim_decision(
    decision_id: str,
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _authorize(x_internal_service_token)
    lease_minutes = max(1, min(int(payload.get("lease_minutes") or EXECUTION_LEASE_MINUTES), 60))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    result = await db["agent_decisions"].update_one(
        {"decision_id": decision_id, "$or": [
            {"status": "planned"},
            {"status": "execution_failed", "next_retry_at": {"$not": {"$gt": now}}},
            {"status": "executing", "execution_started_at": {
                "$not": {"$gt": now - timedelta(minutes=lease_minutes)},
            }},
        ]},
        {"$set": {"status": "executing", "execution_started_at": now, "updated_at": now},
         "$inc": {"execution_attempts": 1}},
    )
    row = await db["agent_decisions"].find_one({"decision_id": decision_id}, {"_id": 0, "execution_attempts": 1})
    return {"claimed": bool(result.modified_count), "execution_attempts": int((row or {}).get("execution_attempts") or 0)}


@router.patch("/decisions/{decision_id}")
async def update_decision(
    decision_id: str,
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _authorize(x_internal_service_token)
    values = payload.get("set")
    if not isinstance(values, dict) or not values or len(values) > 32:
        raise HTTPException(422, "A bounded set object is required")
    if any(key.split(".", 1)[0] not in _PATCH_ROOTS or key.startswith("_") for key in values):
        raise HTTPException(422, "Decision update contains a field outside the worker contract")
    result = await db["agent_decisions"].update_one(
        {"decision_id": decision_id}, {"$set": _restore_datetimes(values)},
    )
    return {"updated": bool(result.matched_count)}


@router.get("/decisions/failed")
async def failed_decisions(
    limit: int = Query(default=25, ge=1, le=100),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _authorize(x_internal_service_token)
    rows = await db["agent_decisions"].find(
        {"status": "execution_failed", "agent_role": {"$ne": "exception_review_agent"}},
        {"_id": 0, "decision_id": 1, "agent_role": 1, "entity_type": 1, "entity_id": 1,
         "status": 1, "action_execution": 1},
    ).sort("updated_at", 1).limit(limit).to_list(limit)
    return {"decisions": jsonable_encoder(rows)}


@router.get("/decisions/pending-llm")
async def pending_llm_decisions(
    roles: str = Query(..., min_length=1, max_length=500),
    limit: int = Query(default=1, ge=1, le=10),
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _authorize(x_internal_service_token)
    role_names = list(dict.fromkeys(role.strip() for role in roles.split(",") if role.strip()))[:10]
    if not role_names:
        return {"decisions": []}
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rows = await db["agent_decisions"].find(
        {
            "agent_role": {"$in": role_names},
            "metadata.llm": {"$exists": False},
            "metadata.llm_next_retry_at": {"$not": {"$gt": now}},
            "metadata.llm_attempts": {"$not": {"$gte": 3}},
        },
        {"_id": 0},
    ).sort("created_at", -1).limit(limit).to_list(limit)
    return {"decisions": jsonable_encoder(rows)}


@router.post("/decisions/record-exception")
async def record_exception(
    payload: dict,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    _authorize(x_internal_service_token)
    source_id = str(payload.get("source_decision_id") or "").strip()
    if not source_id or len(source_id) > 80:
        raise HTTPException(422, "A valid source decision ID is required")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    result = await db["agent_decisions"].update_one(
        {"decision_id": source_id, "status": "execution_failed"},
        {"$set": {
            "exception_agent": {
                "status": "retry_scheduled",
                "source_role": str(payload.get("source_role") or "")[:80],
                "failed_tool": str(payload.get("failed_tool") or "")[:120],
                "failure_status": str(payload.get("failure_status") or "")[:160],
                "updated_at": now,
            },
            "retry_after": now,
            "updated_at": now,
        }},
    )
    return {"updated": bool(result.matched_count)}
