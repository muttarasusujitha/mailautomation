"""A small state machine; it never lets an LLM choose tools or bypass approvals."""
from datetime import datetime, timezone
import asyncio
import hmac
import re
import secrets
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query
import httpx
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel, Field, field_validator
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.config import get_settings
from shared.database.service import get_db

router = APIRouter()
settings = get_settings()
AGENT_HTTP_TIMEOUT = httpx.Timeout(100.0, connect=10.0)

AGENT_ROLES = {
    "client_requirement_agent",
    "trainer_matching_agent",
    "outreach_agent",
    "commercial_agent",
    "interview_scheduling_agent",
    "exception_review_agent",
    "curriculum_toc_agent",
    "resume_evidence_agent",
    "travel_logistics_agent",
    "payment_control_agent",
}
TASK_TYPES = {
    "analyze_requirement",
    "review_resume_evidence",
    "rank_trainer_matches",
    "prepare_outreach",
    "review_commercials",
    "schedule_interview",
    "review_exception",
    "review_curriculum",
    "prepare_travel_options",
    "review_payment",
}
ROLE_TASKS = {
    "client_requirement_agent": {"analyze_requirement"},
    "resume_evidence_agent": {"review_resume_evidence"},
    "trainer_matching_agent": {"rank_trainer_matches"},
    "outreach_agent": {"prepare_outreach"},
    "commercial_agent": {"review_commercials"},
    "interview_scheduling_agent": {"schedule_interview"},
    "exception_review_agent": {"review_exception"},
    "curriculum_toc_agent": {"review_curriculum"},
    "travel_logistics_agent": {"prepare_travel_options"},
    "payment_control_agent": {"review_payment"},
}
SENSITIVE_KEY_PARTS = ("password", "secret", "token", "private_key", "access_key", "credential")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _internal_token(value: str | None) -> None:
    expected = settings.INTERNAL_SERVICE_TOKEN
    if not expected or not value or not hmac.compare_digest(value, expected):
        raise HTTPException(401, "Valid internal service token required")


def _reject_secrets(value: Any, path: str = "input") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            normalized = str(key).lower().replace("-", "_")
            if any(part in normalized for part in SENSITIVE_KEY_PARTS):
                raise ValueError(f"{path} must contain secret references, not secret values")
            _reject_secrets(child, f"{path}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _reject_secrets(child, f"{path}[{index}]")


async def require_internal(token: str | None = Header(None, alias="X-Internal-Service-Token")):
    _internal_token(token)


async def require_approver(token: str | None = Header(None, alias="X-Workflow-Approver-Token")):
    expected = settings.WORKFLOW_APPROVER_TOKEN
    if not expected:
        raise HTTPException(503, "Workflow approval credential is not configured")
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(403, "Workflow approver credential required")


class StepCreate(BaseModel):
    step_id: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9][a-z0-9_-]*$")
    agent_role: str
    task_type: str
    requires_human_approval: bool = False
    input: dict[str, Any] = Field(default_factory=dict)

    @field_validator("agent_role")
    @classmethod
    def validate_role(cls, value: str) -> str:
        if value not in AGENT_ROLES:
            raise ValueError("agent_role must be one of the registered specialist roles")
        return value

    @field_validator("task_type")
    @classmethod
    def validate_task_type(cls, value: str) -> str:
        if value not in TASK_TYPES:
            raise ValueError("task_type is not allowlisted")
        return value

    @field_validator("input")
    @classmethod
    def limit_input(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(str(value)) > 20000:
            raise ValueError("step input must be 20 KB or smaller")
        _reject_secrets(value)
        return value


class WorkflowCreate(BaseModel):
    workflow_type: str = Field(min_length=3, max_length=80, pattern=r"^[a-z][a-z0-9_-]*$")
    entity_type: str = Field(min_length=2, max_length=64, pattern=r"^[a-z][a-z0-9_-]*$")
    entity_id: str = Field(min_length=1, max_length=160)
    steps: list[StepCreate] = Field(min_length=1, max_length=20)
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("steps")
    @classmethod
    def unique_step_ids(cls, value: list[StepCreate]) -> list[StepCreate]:
        ids = [step.step_id for step in value]
        if len(ids) != len(set(ids)):
            raise ValueError("step_id values must be unique")
        for step in value:
            allowed = ROLE_TASKS.get(step.agent_role, set())
            if step.task_type not in allowed:
                raise ValueError("task_type does not match the assigned agent role")
        return value

    @field_validator("metadata")
    @classmethod
    def safe_metadata(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(str(value)) > 20000:
            raise ValueError("metadata must be 20 KB or smaller")
        _reject_secrets(value, "metadata")
        return value


class ClaimRequest(BaseModel):
    agent_role: str
    lease_seconds: int = Field(default=600, ge=30, le=1800)


class CompleteRequest(BaseModel):
    lease_token: str = Field(min_length=20, max_length=128)
    outcome: Literal["succeeded", "failed", "needs_human_approval"]
    result: dict[str, Any] = Field(default_factory=dict)
    evidence: list[dict[str, Any]] = Field(default_factory=list, max_length=100)

    @field_validator("result", "evidence")
    @classmethod
    def bounded_and_secret_free(cls, value: Any) -> Any:
        if len(str(value)) > 100000:
            raise ValueError("result/evidence must be 100 KB or smaller")
        _reject_secrets(value, "result/evidence")
        return value


class ReviewRequest(BaseModel):
    approved: bool
    reviewer: str = Field(min_length=2, max_length=160)
    comment: str = Field(default="", max_length=2000)


class AgentDispatchRequest(BaseModel):
    orchestration_id: str = Field(pattern=r"^ORC-[A-F0-9]{12}$")
    limit: int = Field(default=25, ge=1, le=100)
    dry_run: bool = False


def _public(workflow: dict[str, Any]) -> dict[str, Any]:
    workflow.pop("_id", None)
    for step in workflow.get("steps", []):
        step.pop("lease_token", None)
    return workflow


def _workflow_id() -> str:
    return "WF-" + uuid.uuid4().hex[:12].upper()


@router.get("/roles", dependencies=[Depends(require_internal)])
async def list_worker_roles():
    return {
        "success": True,
        "workers": [
            {"agent_role": role, "task_types": sorted(task_types)}
            for role, task_types in ROLE_TASKS.items()
        ],
    }


async def _dispatch_one(
    client: httpx.AsyncClient,
    role: str,
    service_url: str,
    request: AgentDispatchRequest,
    headers: dict[str, str],
) -> tuple[str, dict[str, Any] | None, str | None]:
    url = f"{service_url.rstrip('/')}/api/v1/agent-orchestrator/agents/{role}/run"
    try:
        response = await client.post(
            url,
            params={
                "limit": request.limit,
                "dry_run": request.dry_run,
                "orchestration_id": request.orchestration_id,
            },
            headers=headers,
        )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or result.get("orchestration_id") != request.orchestration_id:
            return role, None, "worker_returned_mismatched_orchestration_id"
        return role, result, None
    except Exception as exc:
        return role, None, f"{type(exc).__name__}: {str(exc)[:450]}"


@router.post("/dispatch-agents", dependencies=[Depends(require_internal)])
async def dispatch_agents(
    payload: AgentDispatchRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Own the scheduled fan-out and persist its role-level execution record."""
    now = utcnow()
    run = {
        "orchestration_id": payload.orchestration_id,
        "run_type": "scheduled_agent_fanout",
        "status": "running",
        "dry_run": payload.dry_run,
        "limit": payload.limit,
        "roles_expected": list(settings.agent_workers),
        "roles": {},
        "created_at": now,
        "updated_at": now,
    }
    try:
        await db["orchestration_runs"].insert_one(run)
    except DuplicateKeyError:
        existing = await db["orchestration_runs"].find_one(
            {"orchestration_id": payload.orchestration_id}, {"_id": 0}
        )
        if existing:
            return {"success": True, "idempotent_replay": True, **existing}
        raise HTTPException(409, "Orchestration ID is already in use")

    if not settings.INTERNAL_SERVICE_TOKEN:
        await db["orchestration_runs"].update_one(
            {"orchestration_id": payload.orchestration_id},
            {"$set": {"status": "failed", "error": "internal_token_not_configured", "updated_at": utcnow()}},
        )
        raise HTTPException(503, "Agent worker token is not configured")

    headers = {"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN}
    async with httpx.AsyncClient(timeout=AGENT_HTTP_TIMEOUT) as client:
        dispatched = await asyncio.gather(*(
            _dispatch_one(client, role, url, payload, headers)
            for role, url in settings.agent_workers.items()
        ))

    results = {role: result for role, result, error in dispatched if result is not None}
    failures = {role: error for role, result, error in dispatched if error is not None}
    totals = {
        key: sum(int(result.get(key, 0) or 0) for result in results.values())
        for key in (
            "created", "previewed", "would_execute", "executed",
            "execution_failed", "pending_payment_approval",
        )
    }
    finished_at = utcnow()
    status = "completed" if not failures else "partial_failure" if results else "failed"
    run_result = {
        "status": status,
        "roles": {
            role: {"status": "completed", "result": result}
            for role, result in results.items()
        } | {
            role: {"status": "failed", "error": error}
            for role, error in failures.items()
        },
        "roles_succeeded": len(results),
        "roles_failed": len(failures),
        "totals": totals,
        "updated_at": finished_at,
    }
    await db["orchestration_runs"].update_one(
        {"orchestration_id": payload.orchestration_id}, {"$set": run_result}
    )
    return {
        "success": not failures,
        "orchestration_id": payload.orchestration_id,
        "dry_run": payload.dry_run,
        "roles_run": len(results),
        **totals,
        "agents": results,
        "failures": failures,
    }


@router.get("/runs", dependencies=[Depends(require_internal)])
async def list_orchestration_runs(
    status: str | None = Query(None, max_length=32),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    query = {"status": status} if status else {}
    runs = await db["orchestration_runs"].find(query, {"_id": 0}).sort("created_at", -1).limit(limit).to_list(limit)
    return {"success": True, "runs": runs, "count": len(runs)}


@router.post("", dependencies=[Depends(require_internal)], status_code=201)
async def create_workflow(
    payload: WorkflowCreate,
    idempotency_key: str | None = Header(None, alias="Idempotency-Key"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if idempotency_key and not re.fullmatch(r"[A-Za-z0-9._:-]{8,160}", idempotency_key):
        raise HTTPException(400, "Invalid Idempotency-Key")
    now = utcnow()
    steps = []
    for index, step in enumerate(payload.steps):
        item = step.model_dump()
        item.update({
            "status": "ready" if index == 0 else "blocked",
            "attempt": 0,
            "created_at": now,
        })
        steps.append(item)
    doc = {
        "workflow_id": _workflow_id(),
        "workflow_type": payload.workflow_type,
        "entity_type": payload.entity_type,
        "entity_id": payload.entity_id,
        "status": "running",
        "steps": steps,
        "current_step_id": steps[0]["step_id"],
        "metadata": payload.metadata,
        "version": 1,
        "created_at": now,
        "updated_at": now,
        "audit": [{"event": "workflow_created", "at": now, "by": "service"}],
    }
    if idempotency_key:
        doc["idempotency_key"] = idempotency_key
    try:
        await db["workflow_runs"].insert_one(doc)
    except DuplicateKeyError:
        if idempotency_key:
            existing = await db["workflow_runs"].find_one({"idempotency_key": idempotency_key})
            if existing:
                return {"success": True, "idempotent_replay": True, "workflow": _public(existing)}
        raise HTTPException(409, "Workflow already exists")
    return {"success": True, "idempotent_replay": False, "workflow": _public(doc)}


@router.get("", dependencies=[Depends(require_internal)])
async def list_workflows(
    status: str | None = Query(None, max_length=32),
    entity_type: str | None = Query(None, max_length=64),
    entity_id: str | None = Query(None, max_length=160),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    query = {key: value for key, value in {"status": status, "entity_type": entity_type, "entity_id": entity_id}.items() if value}
    items = await db["workflow_runs"].find(query, {"_id": 0}).sort("updated_at", -1).limit(limit).to_list(limit)
    for item in items:
        _public(item)
    return {"success": True, "workflows": items, "count": len(items)}


@router.get("/{workflow_id}", dependencies=[Depends(require_internal)])
async def get_workflow(workflow_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    workflow = await db["workflow_runs"].find_one({"workflow_id": workflow_id}, {"_id": 0})
    if not workflow:
        raise HTTPException(404, "Workflow not found")
    _public(workflow)
    return {"success": True, "workflow": workflow}


@router.post("/{workflow_id}/steps/{step_id}/claim", dependencies=[Depends(require_internal)])
async def claim_step(
    workflow_id: str,
    step_id: str,
    payload: ClaimRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if payload.agent_role not in AGENT_ROLES:
        raise HTTPException(400, "Unknown agent role")
    now = utcnow()
    lease_token = secrets.token_urlsafe(32)
    workflow = await db["workflow_runs"].find_one_and_update(
        {
            "workflow_id": workflow_id,
            "status": "running",
            "current_step_id": step_id,
            "steps": {"$elemMatch": {
                "step_id": step_id,
                "agent_role": payload.agent_role,
                "$or": [
                    {"status": "ready"},
                    {"status": "running", "lease_expires_at": {"$lte": now}},
                ],
            }},
        },
        {"$set": {
            "steps.$.status": "running",
            "steps.$.lease_token": lease_token,
            "steps.$.lease_expires_at": datetime.fromtimestamp(now.timestamp() + payload.lease_seconds, tz=timezone.utc),
            "steps.$.started_at": now,
            "updated_at": now,
        }, "$inc": {"steps.$.attempt": 1, "version": 1}},
        return_document=ReturnDocument.AFTER,
        projection={"_id": 0},
    )
    if not workflow:
        raise HTTPException(409, "Step is not ready for this agent")
    step = next(item for item in workflow["steps"] if item["step_id"] == step_id)
    return {"success": True, "workflow_id": workflow_id, "step": step}


@router.post("/claim-next", dependencies=[Depends(require_internal)])
async def claim_next_step(
    payload: ClaimRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if payload.agent_role not in AGENT_ROLES:
        raise HTTPException(400, "Unknown agent role")
    now = utcnow()
    workflow = await db["workflow_runs"].find_one(
        {
            "status": "running",
            "steps": {"$elemMatch": {
                "agent_role": payload.agent_role,
                "$or": [
                    {"status": "ready"},
                    {"status": "running", "lease_expires_at": {"$lte": now}},
                ],
            }},
        },
        {"_id": 0},
        sort=[("updated_at", 1)],
    )
    if not workflow:
        return {"success": True, "claimed": False, "step": None}
    step = next((
        item for item in workflow["steps"]
        if item["step_id"] == workflow.get("current_step_id")
        and item["agent_role"] == payload.agent_role
        and (
            item.get("status") == "ready"
            or (item.get("status") == "running" and item.get("lease_expires_at") and item["lease_expires_at"] <= now)
        )
    ), None)
    if not step:
        return {"success": True, "claimed": False, "step": None}
    result = await claim_step(workflow["workflow_id"], step["step_id"], payload, db)
    result["claimed"] = True
    return result


@router.post("/{workflow_id}/steps/{step_id}/complete", dependencies=[Depends(require_internal)])
async def complete_step(
    workflow_id: str,
    step_id: str,
    payload: CompleteRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    workflow = await db["workflow_runs"].find_one({"workflow_id": workflow_id}, {"_id": 0})
    if not workflow:
        raise HTTPException(404, "Workflow not found")
    step_index = next((i for i, step in enumerate(workflow["steps"]) if step["step_id"] == step_id), None)
    if step_index is None:
        raise HTTPException(404, "Step not found")
    step = workflow["steps"][step_index]
    if step.get("status") != "running" or not secrets.compare_digest(step.get("lease_token", ""), payload.lease_token):
        raise HTTPException(409, "Step lease is stale or does not belong to this worker")
    now = utcnow()
    step["result"] = payload.result
    step["evidence"] = payload.evidence
    step["completed_at"] = now
    step.pop("lease_token", None)
    step.pop("lease_expires_at", None)
    audit_event = {"event": payload.outcome, "step_id": step_id, "at": now, "by": step["agent_role"]}
    if payload.outcome == "succeeded":
        step["status"] = "succeeded"
        if step.get("requires_human_approval"):
            step["status"] = "waiting_approval"
            workflow["status"] = "waiting_approval"
        elif step_index + 1 == len(workflow["steps"]):
            workflow["status"] = "completed"
            workflow["current_step_id"] = None
        else:
            next_step = workflow["steps"][step_index + 1]
            next_step["status"] = "ready"
            workflow["current_step_id"] = next_step["step_id"]
    elif payload.outcome == "needs_human_approval":
        step["status"] = "waiting_approval"
        workflow["status"] = "waiting_approval"
    else:
        step["status"] = "failed"
        workflow["status"] = "failed"
    workflow["updated_at"] = now
    workflow["version"] += 1
    workflow.setdefault("audit", []).append(audit_event)
    updated = await db["workflow_runs"].replace_one(
        {"workflow_id": workflow_id, "version": workflow["version"] - 1}, workflow
    )
    if updated.modified_count != 1:
        raise HTTPException(409, "Workflow changed concurrently; reload before retrying")
    return {"success": True, "workflow": workflow}


@router.post("/{workflow_id}/steps/{step_id}/review", dependencies=[Depends(require_approver)])
async def review_step(
    workflow_id: str,
    step_id: str,
    payload: ReviewRequest,
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    workflow = await db["workflow_runs"].find_one({"workflow_id": workflow_id}, {"_id": 0})
    if not workflow:
        raise HTTPException(404, "Workflow not found")
    step_index = next((i for i, step in enumerate(workflow["steps"]) if step["step_id"] == step_id), None)
    if step_index is None or workflow["steps"][step_index].get("status") != "waiting_approval":
        raise HTTPException(409, "Step is not waiting for human approval")
    now = utcnow()
    step = workflow["steps"][step_index]
    step["review"] = {"approved": payload.approved, "reviewer": payload.reviewer, "comment": payload.comment, "at": now}
    step["status"] = "approved" if payload.approved else "rejected"
    if payload.approved and step_index + 1 < len(workflow["steps"]):
        next_step = workflow["steps"][step_index + 1]
        next_step["status"] = "ready"
        workflow["current_step_id"] = next_step["step_id"]
        workflow["status"] = "running"
    else:
        workflow["current_step_id"] = None
        workflow["status"] = "completed" if payload.approved else "rejected"
    workflow["updated_at"] = now
    workflow["version"] += 1
    workflow.setdefault("audit", []).append({
        "event": "human_approved" if payload.approved else "human_rejected",
        "step_id": step_id,
        "at": now,
        "by": payload.reviewer,
    })
    updated = await db["workflow_runs"].replace_one(
        {"workflow_id": workflow_id, "version": workflow["version"] - 1}, workflow
    )
    if updated.modified_count != 1:
        raise HTTPException(409, "Workflow changed concurrently; reload before retrying")
    return {"success": True, "workflow": workflow}


@router.post("/{workflow_id}/steps/{step_id}/retry", dependencies=[Depends(require_approver)])
async def retry_step(workflow_id: str, step_id: str, db: AsyncIOMotorDatabase = Depends(get_db)):
    workflow = await db["workflow_runs"].find_one({"workflow_id": workflow_id}, {"_id": 0})
    if not workflow:
        raise HTTPException(404, "Workflow not found")
    step_index = next((i for i, step in enumerate(workflow["steps"]) if step["step_id"] == step_id), None)
    if step_index is None or workflow["steps"][step_index].get("status") != "failed":
        raise HTTPException(409, "Only a failed step can be retried")
    now = utcnow()
    step = workflow["steps"][step_index]
    step["status"] = "ready"
    step.pop("lease_token", None)
    step.pop("lease_expires_at", None)
    step.pop("completed_at", None)
    step.pop("result", None)
    step.pop("evidence", None)
    step.pop("review", None)
    workflow["current_step_id"] = step_id
    workflow["status"] = "running"
    workflow["updated_at"] = now
    workflow["version"] += 1
    workflow.setdefault("audit", []).append({"event": "step_retry_authorized", "step_id": step_id, "at": now})
    updated = await db["workflow_runs"].replace_one(
        {"workflow_id": workflow_id, "version": workflow["version"] - 1}, workflow
    )
    if updated.modified_count != 1:
        raise HTTPException(409, "Workflow changed concurrently; reload before retrying")
    return {"success": True, "workflow": workflow}
