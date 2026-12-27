import asyncio
import hashlib
import hmac
import json
import logging
import math
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.encoders import jsonable_encoder
import httpx
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from shared.database.service import get_db
from app.config import get_settings

router = APIRouter()
settings = get_settings()
logger = logging.getLogger(__name__)

AGENT_ROLES = {
    "client_requirement_agent": "Understands client emails and requirement completeness.",
    "trainer_matching_agent": "Finds and ranks matching trainers.",
    "outreach_agent": "Plans trainer/client emails and follow-ups.",
    "commercial_agent": "Compares one-time, per-day, and commercial risk.",
    "interview_scheduling_agent": "Plans interview slots, Meet links, and start notices.",
    "exception_review_agent": "Escalates low-confidence or failed automation.",
    "curriculum_toc_agent": "Checks generated ToCs against requested duration, scope, and trainer-facing day density.",
    "resume_evidence_agent": "Builds trainer profiles from extracted resume facts and reports match evidence.",
    "travel_logistics_agent": "Coordinates trainer travel and accommodation details before purchase.",
    "payment_control_agent": "Validates payment requests and holds money movement for finance approval.",
}

SAFE_AUTO_ACTIONS = {
    "observe",
    "classify",
    "recommend",
    "log_decision",
    "send_reminder",
    "sync_inbox",
}

# Routine workflow decisions proceed automatically. Money movement is the
# single action class that must wait for explicit finance approval.
PAYMENT_APPROVAL_ACTIONS = {
    "payment",
    "make_payment",
    "process_payment",
    "pay_vendor",
    "refund",
    "issue_refund",
    "payout",
    "disbursement",
    "transfer_funds",
    "execute_booking_with_phonepe",
}

AGENTIC_LLM_ROLES = set(AGENT_ROLES)
# The central admin route historically handled all roles together. A role
# worker should generate at most one wording result per run to avoid multiplying
# LLM calls across the ten independently scheduled processes.
AGENTIC_WORDING_BATCH_SIZE = 1 if settings.AGENT_ROLE else len(AGENTIC_LLM_ROLES)
# A decision whose wording the LLM could not produce waits before it is asked
# again, and is left template-only after the last attempt.
AGENTIC_WORDING_RETRY_MINUTES = (15, 60, 240)
AGENTIC_WORDING_MAX_ATTEMPTS = 3

# Failed tool executions retry with exponential backoff and stop after the
# last attempt. A claim whose worker died is reclaimed once its lease expires.
EXECUTION_RETRY_MINUTES = (5, 15, 60, 240)
EXECUTION_MAX_ATTEMPTS = 5
EXECUTION_LEASE_MINUTES = 15
# Outcomes that a retry cannot change are terminal on the first attempt.
NON_RETRYABLE_EXECUTION_STATUSES = {
    "requirement_not_found",
    "source_not_found",
    "task_not_found",
    "extraction_missing",
    "required_evidence_missing",
    "inputs_invalid",
    "executor_not_available",
    "action_not_allowlisted",
    "role_tool_not_allowlisted",
}

# Every automatically callable capability is explicitly listed here. A role
# cannot invoke another role's tools, and the executor below accepts only the
# action-to-tool bindings defined by this policy.
AGENT_TOOLS = {
    "client_requirement_agent": ["record_agent_decision", "persist_requirement_findings"],
    "trainer_matching_agent": ["record_agent_decision", "refresh_trainer_matches", "rank_existing_matches"],
    "outreach_agent": ["record_agent_decision", "prepare_contextual_outreach"],
    "commercial_agent": ["record_agent_decision", "calculate_commercial_summary", "persist_commercial_findings"],
    "interview_scheduling_agent": ["record_agent_decision", "queue_due_interview_notice"],
    "exception_review_agent": ["record_agent_decision", "record_retryable_failure"],
    "curriculum_toc_agent": ["record_agent_decision", "persist_toc_quality_audit"],
    "resume_evidence_agent": ["record_agent_decision", "materialize_resume_evidence", "activate_valid_trainer_profile"],
    "travel_logistics_agent": ["record_agent_decision", "persist_travel_options", "execute_booking_with_phonepe"],
    "payment_control_agent": ["record_agent_decision", "create_payment_approval_gate"],
}

ACTION_TOOL = {
    "recommend": "record_agent_decision",
    "request_profile_completion": "record_agent_decision",
    "retry_resume_extraction": "record_agent_decision",
    "preserve_existing_exclusion": "record_agent_decision",
    "payment": "create_payment_approval_gate",
    "refresh_trainer_matches": "refresh_trainer_matches",
    "rank_existing_matches": "rank_existing_matches",
    "calculate_commercial_summary": "calculate_commercial_summary",
    "record_requirement_findings": "persist_requirement_findings",
    "prepare_contextual_outreach": "prepare_contextual_outreach",
    "request_commercial_inputs": "persist_commercial_findings",
    "record_retryable_failure": "record_retryable_failure",
    "send_reminder": "queue_due_interview_notice",
    "record_toc_quality": "persist_toc_quality_audit",
    "profile_evidence_ready": "materialize_resume_evidence",
    "activate_trainer_profile": "activate_valid_trainer_profile",
    "prepare_travel_options": "persist_travel_options",
    "execute_booking_with_phonepe": "execute_booking_with_phonepe",
}


class AgentDecisionCreate(BaseModel):
    agent_role: str
    entity_type: str
    entity_id: str
    observation: str = ""
    decision: str
    action: str
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    reason: str = ""
    status: str = "planned"
    requires_human: bool = False
    metadata: Dict[str, Any] = Field(default_factory=dict)


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _now() -> datetime:
    return datetime.utcnow()


async def _travel_service_request(
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Call the travel-task owner instead of reading or mutating its collection."""
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise RuntimeError("Internal service authentication is not configured")
    url = f"{settings.TRAVEL_SERVICE_URL.rstrip('/')}/api/v1/travel/internal{path}"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.request(
            method,
            url,
            params=params,
            json=payload,
            headers={"X-Internal-Service-Token": token},
        )
        response.raise_for_status()
        data = response.json()
    return data if isinstance(data, dict) else {}


async def _requirements_service_request(
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise RuntimeError("Internal service authentication is not configured")
    url = f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal{path}"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.request(
            method,
            url,
            params=params,
            json=payload,
            headers={"X-Internal-Service-Token": token},
        )
        response.raise_for_status()
        data = response.json()
    return data if isinstance(data, dict) else {}


async def _trainer_service_request(
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise RuntimeError("Internal service authentication is not configured")
    url = f"{settings.TRAINER_SERVICE_URL.rstrip('/')}{path}"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.request(
            method,
            url,
            params=params,
            json=payload,
            headers={"X-Internal-Service-Token": token},
        )
        response.raise_for_status()
        data = response.json()
    return data if isinstance(data, dict) else {}


async def _curriculum_service_request(
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise RuntimeError("Internal service authentication is not configured")
    url = f"{settings.CURRICULUM_SERVICE_URL.rstrip('/')}/api/v1/toc{path}"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.request(
            method,
            url,
            params=params,
            json=payload,
            headers={"X-Internal-Service-Token": token},
        )
        response.raise_for_status()
        data = response.json()
    return data if isinstance(data, dict) else {}


async def _resume_evidence_service_request(
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise RuntimeError("Internal service authentication is not configured")
    url = f"{settings.RESUME_EVIDENCE_SERVICE_URL.rstrip('/')}/api/v1/resume-uploads{path}"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.request(
            method,
            url,
            params=params,
            json=payload,
            headers={"X-Internal-Service-Token": token},
        )
        response.raise_for_status()
        data = response.json()
    return data if isinstance(data, dict) else {}


async def _email_service_request(
    method: str,
    path: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    token = settings.INTERNAL_SERVICE_TOKEN
    if not token:
        raise RuntimeError("Internal service authentication is not configured")
    url = f"{settings.EMAIL_SERVICE_URL.rstrip('/')}/api/v1/emails{path}"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.request(
            method,
            url,
            params=params,
            json=payload,
            headers={"X-Internal-Service-Token": token},
        )
        response.raise_for_status()
        data = response.json()
    return data if isinstance(data, dict) else {}


def _confidence(*values: Any) -> float:
    """Preserve explicit zero; treat malformed/out-of-range scores as uncertain."""
    for value in values:
        if value is None or value == "":
            continue
        try:
            score = float(value)
        except (TypeError, ValueError):
            return 0.0
        return score if math.isfinite(score) and 0.0 <= score <= 1.0 else 0.0
    return 0.65


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _requires_human(action: str, confidence: float, explicit: bool = False) -> bool:
    normalized_action = re.sub(r"[^a-z0-9]+", "_", _clean(action).lower()).strip("_")
    return normalized_action in PAYMENT_APPROVAL_ACTIONS


def _backoff(minutes: tuple, attempt: int) -> timedelta:
    return timedelta(minutes=minutes[min(max(attempt, 1), len(minutes)) - 1])


def _execution_due(decision: Dict[str, Any], now: datetime) -> bool:
    """A failed decision is due after its backoff; a claim is stale after its lease."""
    status = _clean(decision.get("status"))
    if status == "execution_failed":
        next_retry_at = decision.get("next_retry_at")
        return not isinstance(next_retry_at, datetime) or next_retry_at <= now
    if status == "executing":
        started = decision.get("execution_started_at")
        return not isinstance(started, datetime) or started <= now - timedelta(minutes=EXECUTION_LEASE_MINUTES)
    return False


def _select_agent_candidates(
    candidates: List[Optional[AgentDecisionCreate]], agent_role: Optional[str],
) -> List[Optional[AgentDecisionCreate]]:
    if not agent_role:
        return candidates
    if agent_role not in AGENT_ROLES:
        raise HTTPException(404, f"Unknown agent role: {agent_role}")
    return [candidate for candidate in candidates if candidate and candidate.agent_role == agent_role]


async def _log_decision(
    db: AsyncIOMotorDatabase,
    payload: AgentDecisionCreate,
    deduplicate: bool = False,
    orchestration_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if payload.agent_role not in AGENT_ROLES:
        raise HTTPException(400, f"Unknown agent_role: {payload.agent_role}")
    if settings.AGENT_ROLE:
        response = await _agent_control_state("POST", "/decisions/plan", payload={
            "decision": payload.model_dump(),
            "deduplicate": deduplicate,
            "orchestration_id": orchestration_id,
        })
        decision = response.get("decision")
        return decision if isinstance(decision, dict) else None
    now = _now()
    doc = payload.model_dump()
    requested_status = _clean(doc.get("status")) or "planned"
    doc["decision_status"] = requested_status
    if _requires_human(payload.action, payload.confidence, payload.requires_human):
        doc["status"] = "pending_payment_approval"
    elif payload.action in ACTION_TOOL:
        doc["status"] = "planned"
    if deduplicate:
        # MongoDB's built-in unique _id index arbitrates concurrent runs.
        # Include evidence so changed confidence or metadata creates a new decision.
        fingerprint = json.dumps(doc, sort_keys=True, default=str, separators=(",", ":"))
        doc["_id"] = "agent:" + hashlib.sha256(fingerprint.encode()).hexdigest()
    doc.update(
        {
            "decision_id": f"AGD-{uuid.uuid4().hex[:10].upper()}",
            "requires_human": _requires_human(payload.action, payload.confidence, payload.requires_human),
            "created_at": now,
            "updated_at": now,
        }
    )
    if orchestration_id:
        doc["orchestration_id"] = orchestration_id
    try:
        await db["agent_decisions"].insert_one(doc)
    except DuplicateKeyError:
        if not deduplicate:
            raise
        find_one = getattr(db["agent_decisions"], "find_one", None)
        existing = await find_one({"_id": doc["_id"]}, {"_id": 0}) if find_one else None
        # A failed dispatch is retried once its backoff has passed, and an
        # abandoned claim once its lease has expired; a queued, completed, or
        # abandoned decision is never enqueued twice by repeated runs.
        if existing and _execution_due(existing, now):
            return existing
        return None
    doc.pop("_id", None)
    return doc


def _restore_state_dates(value):
    if isinstance(value, dict):
        restored = {}
        for key, item in value.items():
            if isinstance(item, str) and (key.endswith("_at") or key.endswith("_after")):
                try:
                    restored[key] = datetime.fromisoformat(item.replace("Z", "+00:00"))
                    continue
                except ValueError:
                    pass
            restored[key] = _restore_state_dates(item)
        return restored
    if isinstance(value, list):
        return [_restore_state_dates(item) for item in value]
    return value


async def _agent_control_state(method: str, path: str, *, params=None, payload=None) -> Dict[str, Any]:
    """Use agent-control as the sole owner of durable agent decision state."""
    if not settings.INTERNAL_SERVICE_TOKEN:
        raise RuntimeError("INTERNAL_SERVICE_TOKEN is required for agent decision state")
    base_url = settings.AGENT_CONTROL_SERVICE_URL.rstrip("/")
    async with httpx.AsyncClient(timeout=25) as client:
        response = await client.request(
            method,
            f"{base_url}/api/v1/agent-orchestrator/internal/worker-state{path}",
            params=params,
            json=jsonable_encoder(payload) if payload is not None else None,
            headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
        )
        response.raise_for_status()
        result = response.json()
    return _restore_state_dates(result) if isinstance(result, dict) else {}


def _matching_decision(requirement: Dict[str, Any], shortlist: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    req_id = _clean(requirement.get("requirement_id"))
    if not req_id:
        return None
    trainers = shortlist.get("top_trainers") or []
    ranked = []
    for trainer in trainers:
        if not isinstance(trainer, dict) or not trainer.get("trainer_id"):
            continue
        if _clean(trainer.get("pipeline_status") or trainer.get("status")).lower() in {"declined", "rejected", "unavailable"}:
            continue
        try:
            score = float(trainer.get("match_score") or 0)
        except (TypeError, ValueError):
            score = 0
        score = score if math.isfinite(score) and 0 <= score <= 100 else 0
        ranked.append({"trainer_id": str(trainer["trainer_id"]), "match_score": score})
    ranked.sort(key=lambda row: (-row["match_score"], row["trainer_id"]))
    confidence = ranked[0]["match_score"] / 100 if ranked else 0
    return AgentDecisionCreate(
        agent_role="trainer_matching_agent", entity_type="requirement", entity_id=req_id,
        observation=f"Found {len(ranked)} eligible trainers in the existing shortlist.",
        decision="Rank the current shortlist for the next workflow step." if ranked else "Refresh eligible trainer matches for this requirement.",
        action="rank_existing_matches" if ranked else "refresh_trainer_matches", confidence=confidence,
        reason="Uses existing matching scores; availability and commercial approval still need verification.",
        metadata={"ranked_trainers": ranked},
    )


def _outreach_decision(email: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    requirement = _client_decision(email)
    if not requirement:
        return None
    missing = requirement.metadata.get("missing_fields", [])
    return AgentDecisionCreate(
        agent_role="outreach_agent", entity_type="client_email", entity_id=requirement.entity_id,
        observation=requirement.observation,
        decision="Prepare a clarification request for missing fields." if missing else "Review trainer shortlist and outreach eligibility before preparing emails.",
        action="prepare_contextual_outreach", confidence=requirement.confidence,
        reason="Outreach uses stored recipients and prior correspondence; automation handles routine follow-up.",
        metadata={"missing_fields": missing, "requirement_id": email.get("requirement_id")},
    )


def _exception_decision(candidate: Any) -> Optional[AgentDecisionCreate]:
    if isinstance(candidate, AgentDecisionCreate):
        return None
    if not isinstance(candidate, dict) or _clean(candidate.get("status")) != "execution_failed":
        return None
    source_id = _clean(candidate.get("decision_id"))
    if not source_id or _clean(candidate.get("agent_role")) == "exception_review_agent":
        return None
    execution = candidate.get("action_execution") or {}
    return AgentDecisionCreate(
        agent_role="exception_review_agent", entity_type="agent_decision", entity_id=source_id,
        observation=f"Tool execution failed for role {_clean(candidate.get('agent_role')) or 'unknown'}.",
        decision="Record the failure and allow the scheduler to retry the original action automatically.",
        action="record_retryable_failure", confidence=0.99,
        reason="Operational failures use bounded automatic retries; this action does not create a human approval gate.",
        metadata={"source_decision_id": source_id, "source_role": _clean(candidate.get("agent_role")),
                  "tool": _clean(execution.get("tool")), "failure_status": _clean(execution.get("status"))},
    )


def _client_decision(email: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    extracted = email.get("extracted") or {}
    if not isinstance(extracted, dict):
        extracted = {}
    email_id = _clean(email.get("email_id"))
    if not email_id:
        return None
    missing = []
    if not _clean(extracted.get("technology_needed") or extracted.get("domain")):
        missing.append("technology")
    from shared.requirement_duration import training_duration
    duration = training_duration(email)
    if not (duration.get("duration_days") or duration.get("duration_hours")):
        missing.append("duration")
    if not _clean(extracted.get("budget_total") or extracted.get("budget_per_day") or email.get("budget")):
        missing.append("budget")
    confidence = _confidence(email.get("auto_send_confidence"), email.get("confidence"), extracted.get("confidence"))
    if missing:
        return AgentDecisionCreate(
            agent_role="client_requirement_agent",
            entity_type="client_email",
            entity_id=email_id,
            observation=f"Client request is missing: {', '.join(missing)}.",
            decision="Ask client for missing requirement details before trainer outreach.",
            action="record_requirement_findings",
            confidence=min(confidence, 0.75),
            reason="Requirement is incomplete.",
            metadata={"missing_fields": missing, "subject": email.get("subject")},
        )
    return AgentDecisionCreate(
        agent_role="client_requirement_agent",
        entity_type="client_email",
        entity_id=email_id,
        observation="Client request has core requirement fields.",
        decision="Proceed with trainer matching and commercial analysis.",
        action="record_requirement_findings",
        confidence=confidence,
        reason="Technology, duration, and budget are present.",
        metadata={"subject": email.get("subject"), "requirement_id": email.get("requirement_id"), "missing_fields": []},
    )


def _commercial_decision(requirement: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    req_id = _clean(requirement.get("requirement_id"))
    if not req_id:
        return None
    budget = requirement.get("budget") or requirement.get("client_budget") or requirement.get("budget_total")
    dates = requirement.get("training_dates") or requirement.get("preferred_dates")
    if budget and dates:
        return AgentDecisionCreate(
            agent_role="commercial_agent",
            entity_type="requirement",
            entity_id=req_id,
            observation=f"Requirement has budget {budget} and date range {dates}.",
            decision="Compare one-time and day-wise commercial models with TDS shown separately.",
            action="calculate_commercial_summary",
            confidence=0.86,
            reason="Budget and dates are enough for deterministic 30/70/TDS calculation.",
            metadata={"budget": budget, "dates": dates},
        )
    return AgentDecisionCreate(
        agent_role="commercial_agent",
        entity_type="requirement",
        entity_id=req_id,
        observation="Commercial inputs are incomplete.",
        decision="Request missing budget/date/rate details before final commercial recommendation.",
        action="request_commercial_inputs",
        confidence=0.62,
        reason="Commercial calculation needs budget and duration/date basis.",
        metadata={"budget": budget, "dates": dates},
    )


def _interview_decision(log: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    email_id = _clean(log.get("email_id"))
    if not email_id:
        return None
    link = _clean(log.get("interview_link") or log.get("meet_link"))
    raw_interview_at = log.get("interview_at")
    if not link or not raw_interview_at:
        return None
    parsed_link = urlparse(link)
    if parsed_link.scheme != "https" or parsed_link.hostname != "meet.google.com":
        return None
    try:
        interview_at = raw_interview_at if isinstance(raw_interview_at, datetime) else datetime.fromisoformat(str(raw_interview_at).replace("Z", "+00:00"))
        if interview_at.tzinfo is None:
            interview_at = interview_at.replace(tzinfo=timezone.utc)
        if interview_at <= datetime.now(timezone.utc):
            return None
    except (TypeError, ValueError):
        return None
    return AgentDecisionCreate(
        agent_role="interview_scheduling_agent",
        entity_type="email_log",
        entity_id=email_id,
        observation="Interview is scheduled with a Google Meet link.",
        decision="Send exact start-time notice to trainer and client during the meeting window.",
        action="send_reminder",
        confidence=0.9,
        reason="Scheduled interview has start time and meeting link.",
        metadata={
            "requirement_id": log.get("requirement_id"),
            "interview_at": interview_at.isoformat(),
            "client_email": log.get("client_email"),
            "trainer_email": log.get("trainer_email") or log.get("to_email") or log.get("recipient"),
        },
    )


def _toc_quality_decision(toc_doc: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    toc_id = _clean(toc_doc.get("toc_id"))
    if not toc_id:
        return None
    toc = toc_doc.get("toc") or {}
    days = toc.get("days") or []
    expected_days = _safe_int(toc_doc.get("duration_days") or toc.get("duration_days"), 0)
    overloads = []
    for index, day in enumerate(days, start=1):
        if not isinstance(day, dict):
            continue
        topics = day.get("subtopics") or day.get("topics") or []
        body_words = sum(len(str(value).split()) for value in topics)
        if len(topics) > 6 or body_words > 120:
            overloads.append({
                "day": _safe_int(day.get("day") or day.get("day_number"), index),
                "topic_count": len(topics),
                "word_count": body_words,
            })
    quality = toc.get("quality") or {}
    evaluation = quality.get("content_evaluation") or {}
    issues = list(evaluation.get("issues") or [])[:12]
    if expected_days and len(days) != expected_days:
        issues.append(f"Generated {len(days)} days for a {expected_days}-day request")
    decision_text = (
        f"Record {len(overloads)} dense day(s) for a concise trainer-facing outline; preserve all generated source topics."
        if overloads else "ToC fits its requested duration and trainer-facing day-density limits."
    )
    return AgentDecisionCreate(
        agent_role="curriculum_toc_agent",
        entity_type="toc_generation",
        entity_id=toc_id,
        observation=f"Generated {len(days)} day(s); requested duration is {expected_days or 'unspecified'} day(s).",
        decision=decision_text,
        action="record_toc_quality",
        confidence=0.92 if expected_days and len(days) == expected_days else 0.78,
        reason="Deterministic checks use stored curriculum quality findings, requested duration, and daily topic density.",
        status="compaction_required" if overloads or issues else "quality_checked",
        metadata={
            "domain": _clean(toc_doc.get("domain") or toc.get("domain")),
            "duration_days": expected_days,
            "generated_days": len(days),
            "overloaded_days": overloads,
            "quality_status": _clean(quality.get("status") or evaluation.get("status")),
            "quality_issues": issues[:12],
        },
    )


async def _resume_evidence_decision(upload: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    upload_id = _clean(upload.get("upload_id"))
    if not upload_id:
        return None
    extracted = upload.get("extracted_data") or {}
    if not isinstance(extracted, dict):
        extracted = {}
    skills = extracted.get("skills") or extracted.get("technologies") or []
    if isinstance(skills, str):
        skills = [part.strip() for part in re.split(r"[,;\n]", skills) if part.strip()]
    certifications = extracted.get("certifications") or []
    if not isinstance(certifications, list):
        certifications = [str(certifications)] if certifications else []
    trainer_id = _clean(upload.get("trainer_id"))
    parsed = bool(extracted.get("name") or extracted.get("email") or skills)
    profile_status = "profile_not_created"
    if parsed and trainer_id:
        try:
            response = await _trainer_service_request(
                "GET", "/api/v1/trainers/internal/agent-trainer-state", params={"trainer_id": trainer_id},
            )
            existing = response.get("trainer") or {}
        except Exception as exc:
            logger.warning("Trainer state lookup failed for resume %s: %s", upload_id, type(exc).__name__)
            existing = {}
        if _clean(existing.get("status")).lower() in {"rejected", "declined"}:
            profile_status = "existing_trainer_rejected"
    return AgentDecisionCreate(
        agent_role="resume_evidence_agent",
        entity_type="resume_upload",
        entity_id=upload_id,
        observation=f"Parsed resume profile has {len(skills)} skill(s), {len(certifications)} certification(s), and {bool(extracted.get('experience_years'))} explicit experience data.",
        decision="Use extracted, source-backed skills and experience in trainer matching." if parsed else "Keep the upload out of trainer matching until automatic extraction succeeds.",
        action="profile_evidence_ready" if parsed and profile_status != "existing_trainer_rejected" else "retry_resume_extraction",
        confidence=0.9 if parsed and skills else 0.55,
        reason="Resume facts are summarized without copying contact details or full resume text into the agent log.",
        status=profile_status if parsed else "extraction_retry_required",
        metadata={
            "trainer_id": trainer_id,
            "processing_status": _clean(upload.get("processing_status")),
            "skill_evidence": [str(item)[:100] for item in skills[:30]],
            "certification_evidence": [str(item)[:100] for item in certifications[:20]],
            "experience_years": extracted.get("experience_years"),
            "evidence_source": _clean(extracted.get("extraction_method") or upload.get("source_category") or "resume_parser"),
        },
    )


async def _trainer_application_decision(profile: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    owner_id = _clean(profile.get("owner_user_id"))
    upload_id = _clean(profile.get("resume_upload_id"))
    profile_id = owner_id or upload_id
    if not profile_id or _clean(profile.get("status")).lower() != "pending_review":
        return None
    upload = None
    if upload_id:
        try:
            response = await _resume_evidence_service_request(
                "GET", f"/internal/uploads/{upload_id}/agent-record",
            )
            upload = response.get("upload") or None
        except Exception as exc:
            logger.warning("Resume evidence lookup failed for application %s: %s", profile_id, type(exc).__name__)
    required_present = bool(
        _clean(profile.get("profile_name")) and _clean(profile.get("email"))
        and profile.get("domains") and profile.get("skills") and upload
    )
    if not required_present:
        return AgentDecisionCreate(
            agent_role="resume_evidence_agent", entity_type="trainer_application", entity_id=profile_id,
            observation="Trainer application is missing validated profile or resume evidence.",
            decision="Send an automated request for the missing profile fields or resume upload.",
            action="request_profile_completion", confidence=0.99,
            reason="The self-service submission needs a name, verified account email, at least one domain and skill, and a stored resume.",
            status="completion_required", metadata={"resume_upload_present": bool(upload)},
        )

    email = _clean(profile.get("email")).lower()
    try:
        response = await _trainer_service_request(
            "GET", "/api/v1/trainers/internal/agent-trainer-state", params={"email": email},
        )
        prior = response.get("trainer") or {}
    except Exception as exc:
        logger.warning("Trainer state lookup failed for application %s: %s", profile_id, type(exc).__name__)
        prior = {}
    if _clean((prior or {}).get("status")).lower() in {"rejected", "declined"}:
        return AgentDecisionCreate(
            agent_role="resume_evidence_agent", entity_type="trainer_application", entity_id=profile_id,
            observation="An existing trainer record is marked rejected or declined.",
            decision="Keep the existing exclusion and record the automated application outcome.",
            action="preserve_existing_exclusion", confidence=1.0, status="excluded",
            reason="Automated intake does not reverse an explicit prior exclusion.",
            metadata={"trainer_id": _clean((prior or {}).get("trainer_id"))},
        )
    # The decision fingerprint must be stable across runs, so no new ID is
    # generated here; the activation tool assigns one when none exists.
    trainer_id = _clean((prior or {}).get("trainer_id") or (upload or {}).get("trainer_id"))
    skills = []
    for item in profile.get("skills") or []:
        if isinstance(item, dict):
            skills.extend([_clean(item.get("name")), *[_clean(value) for value in item.get("subskills") or []]])
        elif item:
            skills.append(_clean(item))
    skills = list(dict.fromkeys(value for value in skills if value))
    domains = profile.get("domains") or []
    try:
        experience_years = float(profile.get("experience_years") or 0)
    except (TypeError, ValueError):
        experience_years = 0.0
    if not math.isfinite(experience_years) or not 0 <= experience_years <= 70:
        experience_years = 0.0
    return AgentDecisionCreate(
        agent_role="resume_evidence_agent", entity_type="trainer_application", entity_id=profile_id,
        observation="Application fields passed validation and a resume is stored.",
        decision="Create the trainer matching profile and activate the submitted application automatically.",
        action="activate_trainer_profile", confidence=0.99, status="planned",
        reason="Identity is bound to the signed-in trainer account; required profile fields and resume storage are present.",
        metadata={"trainer_id": trainer_id, "domain_count": len(domains), "skill_count": len(skills), "resume_upload_id": upload_id},
    )


def _travel_logistics_decision(task: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    task_id = _clean(task.get("booking_task_id"))
    if not task_id:
        return None
    status = _clean(task.get("status")).lower()
    required = [name for name, enabled in (("ticket", task.get("ticket_required")), ("hotel", task.get("hotel_required"))) if enabled]
    missing = [
        name for name, value in (
            ("training dates", task.get("training_dates")),
            ("trainer origin", task.get("trainer_origin")),
            ("venue", task.get("venue_address")),
        ) if not _clean(value)
    ]
    quotes = ((task.get("live_flight_search") or {}).get("quotes") or [])
    
    # NEW: If payment approved and booking not initiated, execute booking
    if status == "payment_approved" and not task.get("payment_initiated"):
        return AgentDecisionCreate(
            agent_role="travel_logistics_agent",
            entity_type="travel_booking",
            entity_id=task_id,
            observation=f"Payment approved. Ready to execute booking for: {', '.join(required) or 'ticket'}.",
            decision="Execute booking with PhonePe payment initiation.",
            action="execute_booking_with_phonepe",
            confidence=0.95,
            reason="Payment approved. Will initiate PhonePe payment and generate payment link for trainer.",
            status="executing_booking",
            metadata={
                "requirement_id": _clean(task.get("requirement_id")),
                "trainer_id": _clean(task.get("trainer_id")),
                "required_items": required,
                "missing_details": [],
                "quote_count": len(quotes),
                "currency": "INR",
                "auto_book": True
            }
        )
    
    # Existing logic for coordination
    return AgentDecisionCreate(
        agent_role="travel_logistics_agent",
        entity_type="travel_booking",
        entity_id=task_id,
        observation=f"Travel task is {status or 'unclassified'}; requested items: {', '.join(required) or 'none'}.",
        decision="Collect the missing itinerary details automatically." if missing else "Prepare travel options and route any purchase through payment approval.",
        action="request_travel_details" if missing else "prepare_travel_options",
        confidence=0.9 if not missing else 0.7,
        reason="This role coordinates itinerary and accommodation; it never reserves or pays for travel.",
        status="details_needed" if missing else "options_ready",
        metadata={
            "requirement_id": _clean(task.get("requirement_id")),
            "trainer_id": _clean(task.get("trainer_id")),
            "required_items": required,
            "missing_details": missing,
            "quote_count": len(quotes),
            "currency": "INR",
            "purchase_status": status,
        },
    )


def _payment_control_decision(task: Dict[str, Any]) -> Optional[AgentDecisionCreate]:
    task_id = _clean(task.get("booking_task_id"))
    if not task_id or _clean(task.get("status")).lower() not in {"awaiting_finance_approval", "payment_pending_approval"}:
        return None
    required = []
    if task.get("ticket_required"):
        required.append("ticket")
    if task.get("hotel_required"):
        required.append("hotel")
    quotes = ((task.get("live_flight_search") or {}).get("quotes") or [])
    quote_total = None
    prices = []
    for quote in quotes:
        try:
            amount = float(quote.get("total_price") or quote.get("total") or (quote.get("price") or {}).get("grandTotal"))
        except (TypeError, ValueError):
            continue
        if math.isfinite(amount) and amount >= 0:
            prices.append(amount)
    if prices:
        quote_total = min(prices)
    return AgentDecisionCreate(
        agent_role="payment_control_agent",
        entity_type="payment_approval",
        entity_id=task_id,
        observation=f"Travel purchase requires finance approval for {', '.join(required) or 'requested items'}.",
        decision="Validate the travel request and send it to the payment approval queue; do not reserve or charge.",
        action="payment",
        confidence=0.95 if task.get("client_authorized") or task.get("client_authorization_text") else 0.75,
        reason="Payment is the app's sole human approval checkpoint. This decision cannot execute a transaction.",
        status="pending_payment_approval",
        requires_human=True,
        metadata={
            "booking_task_id": task_id,
            "requirement_id": _clean(task.get("requirement_id")),
            "required_items": required,
            "lowest_available_flight_quote": quote_total,
            "currency": "INR",
            "client_authorization_present": bool(task.get("client_authorization_text")),
            "payment_gate": True,
        },
    )


async def _execute_toc_quality_audit(db: AsyncIOMotorDatabase, decision: AgentDecisionCreate) -> Dict[str, Any]:
    try:
        result = await _curriculum_service_request(
            "PATCH",
            f"/internal/{decision.entity_id}/agent-quality-audit",
            payload={"findings": decision.metadata},
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {"success": False, "tool": "persist_toc_quality_audit", "status": "source_not_found"}
        logger.warning("Curriculum audit update rejected for %s", decision.entity_id)
        return {"success": False, "tool": "persist_toc_quality_audit", "status": "curriculum_service_unavailable"}
    except Exception as exc:
        logger.warning("Curriculum audit update failed for %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "persist_toc_quality_audit", "status": "curriculum_service_unavailable"}
    return {"success": bool(result.get("updated")), "tool": "persist_toc_quality_audit",
            "status": "audit_saved" if result.get("updated") else "source_not_found"}


async def _execute_resume_evidence(db: AsyncIOMotorDatabase, decision: AgentDecisionCreate) -> Dict[str, Any]:
    try:
        upload_response = await _resume_evidence_service_request(
            "GET", f"/internal/uploads/{decision.entity_id}/agent-record",
        )
        upload = upload_response.get("upload") or {}
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {"success": False, "tool": "materialize_resume_evidence", "status": "source_not_found"}
        return {"success": False, "tool": "materialize_resume_evidence", "status": "resume_service_unavailable"}
    except Exception as exc:
        logger.warning("Resume evidence lookup failed for %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "materialize_resume_evidence", "status": "resume_service_unavailable"}
    if not upload:
        return {"success": False, "tool": "materialize_resume_evidence", "status": "source_not_found"}
    if upload.get("source_category") == "trainer_registration":
        return {"success": False, "tool": "materialize_resume_evidence", "status": "wrong_resume_source"}
    extracted = upload.get("extracted_data") or {}
    if not isinstance(extracted, dict) or not (extracted.get("name") or extracted.get("email") or extracted.get("skills")):
        return {"success": False, "tool": "materialize_resume_evidence", "status": "extraction_missing"}
    trainer_id = _clean(upload.get("trainer_id")) or f"TR-{hashlib.sha256(decision.entity_id.encode()).hexdigest()[:8].upper()}"
    skills = extracted.get("skills") or extracted.get("technologies") or []
    if isinstance(skills, str):
        skills = [part.strip() for part in re.split(r"[,;\n]", skills) if part.strip()]
    now = _now()
    trainer = {
        "trainer_id": trainer_id, "upload_id": decision.entity_id, "resume_upload_id": decision.entity_id,
        "source_sheet": "resume_upload", "source": "resume_upload", "needs_review": False,
        "resume_evidence_status": "auto_extracted", "resume_evidence_updated_at": now, "updated_at": now,
    }
    for field in (
        "name", "email", "phone", "location", "linkedin", "role_designation", "experience_years",
        "experience_raw", "technology_category", "secondary_categories", "domain", "summary",
        "certifications", "training_count", "past_clients", "day_rate", "hourly_rate",
    ):
        value = extracted.get(field)
        if value not in (None, "", []):
            trainer[field] = value
    if skills:
        trainer["skills"] = skills
    try:
        result = await _trainer_service_request(
            "POST", "/api/v1/trainers/internal/resume-profile/confirm",
            payload={"trainer_id": trainer_id, "profile": trainer},
        )
        if result.get("action") == "existing_exclusion_preserved":
            return {"success": True, "tool": "materialize_resume_evidence", "status": "existing_exclusion_preserved"}
        trainer_id = _clean(result.get("trainer_id")) or trainer_id
        await _resume_evidence_service_request(
            "PATCH", f"/internal/uploads/{decision.entity_id}/agent-state",
            payload={"set": {"processing_status": "auto_profiled", "needs_review": False,
                             "trainer_id": trainer_id, "auto_profiled_at": _now()}},
        )
    except Exception as exc:
        logger.warning("Resume profile materialization failed for %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "materialize_resume_evidence", "status": "owner_service_unavailable"}
    return {"success": True, "tool": "materialize_resume_evidence", "status": "profile_updated",
            "trainer_id": trainer_id, "skill_count": len(skills)}


async def _execute_trainer_activation(db: AsyncIOMotorDatabase, decision: AgentDecisionCreate) -> Dict[str, Any]:
    try:
        result = await _trainer_service_request(
            "POST", f"/api/v1/trainers/internal/agent-applications/{decision.entity_id}/activate",
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {"success": False, "tool": "activate_valid_trainer_profile", "status": "source_not_found"}
        logger.warning("Trainer application activation rejected for %s", decision.entity_id)
        return {"success": False, "tool": "activate_valid_trainer_profile", "status": "trainer_service_unavailable"}
    except Exception as exc:
        logger.warning("Trainer application activation failed for %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "activate_valid_trainer_profile", "status": "trainer_service_unavailable"}
    status = _clean(result.get("status"))
    return {"success": status in {"profile_activated", "existing_exclusion_preserved"},
            "tool": "activate_valid_trainer_profile", "status": status or "activation_failed",
            "trainer_id": _clean(result.get("trainer_id"))}


async def _execute_travel_options(db: AsyncIOMotorDatabase, decision: AgentDecisionCreate) -> Dict[str, Any]:
    try:
        result = await _travel_service_request(
            "GET", f"/booking-tasks/{decision.entity_id}",
        )
        task = result.get("task") or {}
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {"success": False, "tool": "persist_travel_options", "status": "source_not_found"}
        logger.warning("Travel task read failed for %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "persist_travel_options", "status": "travel_service_unavailable"}
    except Exception as exc:
        logger.warning("Travel task read failed for %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "persist_travel_options", "status": "travel_service_unavailable"}
    if not task:
        return {"success": False, "tool": "persist_travel_options", "status": "source_not_found"}
    quotes = ((task.get("live_flight_search") or {}).get("quotes") or [])
    audit = {
        "required_items": decision.metadata.get("required_items", []),
        "missing_details": decision.metadata.get("missing_details", []),
        "quote_count": len(quotes),
        "currency": "INR",
        "purchase_status": _clean(task.get("status")),
        "purchase_executed": False,
        "updated_at": _now(),
    }
    try:
        await _travel_service_request(
            "PATCH",
            f"/booking-tasks/{decision.entity_id}",
            payload={"fields": {"agent_logistics": audit, "updated_at": _now()}},
        )
    except Exception as exc:
        logger.warning("Travel task update failed for %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "persist_travel_options", "status": "travel_service_unavailable"}
    return {"success": True, "tool": "persist_travel_options", "status": "options_recorded",
            "quote_count": len(quotes), "purchase_executed": False}


async def _execute_booking_with_phonepe(db: AsyncIOMotorDatabase, decision: AgentDecisionCreate) -> Dict[str, Any]:
    # Kept as a defensive fallback for old decision records. Actual purchases
    # must be initiated by the travel owner after a separately recorded approval.
    return {
        "success": True,
        "tool": "create_payment_approval_gate",
        "status": "pending_payment_approval",
        "approval_required": True,
    }


async def _execute_matching_tool(
    db: AsyncIOMotorDatabase, decision: AgentDecisionCreate,
) -> Dict[str, Any]:
    if decision.action == "rank_existing_matches":
        ranked = decision.metadata.get("ranked_trainers") or []
        return {"success": True, "tool": "rank_existing_matches", "status": "matches_ranked",
                "candidate_count": len(ranked), "top_trainer_id": ranked[0].get("trainer_id") if ranked else ""}
    try:
        result = await _requirements_service_request("GET", f"/by-id/{decision.entity_id}")
        requirement = result.get("requirement") or {}
    except Exception as exc:
        logger.warning("Requirement owner lookup failed for matching %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "refresh_trainer_matches", "status": "requirement_service_unavailable"}
    if not requirement:
        return {"success": False, "tool": "refresh_trainer_matches", "status": "requirement_not_found"}
    try:
        token = settings.INTERNAL_SERVICE_TOKEN
        if not token:
            raise RuntimeError("Internal service authentication is not configured")
        async with httpx.AsyncClient(timeout=45) as client:
            response = await client.post(
                f"{settings.TRAINER_MATCHING_SERVICE_URL.rstrip('/')}/api/v1/trainers/shortlist/{decision.entity_id}/refresh",
                headers={"X-Internal-Service-Token": token},
                json=requirement,
            )
            response.raise_for_status()
            shortlist = response.json()
    except Exception as exc:
        logger.warning("Trainer shortlist refresh failed for %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "refresh_trainer_matches", "status": "matching_service_unavailable"}
    matched_count = shortlist.get("total_matched", 0)
    candidates = shortlist.get("top_trainers_list") or shortlist.get("top_trainers") or []
    candidate_count = len(candidates) if isinstance(candidates, list) else int(candidates or 0)
    return {"success": True, "tool": "refresh_trainer_matches", "status": "matches_refreshed",
            "candidate_count": candidate_count, "total_matched": matched_count}


async def _execute_commercial_summary(
    db: AsyncIOMotorDatabase, decision: AgentDecisionCreate,
) -> Dict[str, Any]:
    try:
        result = await _requirements_service_request("GET", f"/by-id/{decision.entity_id}")
        requirement = result.get("requirement") or {}
    except Exception as exc:
        logger.warning("Requirement owner lookup failed for commercial summary %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "calculate_commercial_summary", "status": "requirement_service_unavailable"}
    if not requirement:
        return {"success": False, "tool": "calculate_commercial_summary", "status": "requirement_not_found"}
    from shared.commercial_policy import commercial_breakdown
    summary = commercial_breakdown(requirement)
    return {"success": not bool(summary.get("invalid")), "tool": "calculate_commercial_summary",
            "status": "calculated" if not summary.get("invalid") else "inputs_invalid",
            "summary": summary}


async def _execute_requirement_or_outreach_context(
    db: AsyncIOMotorDatabase, decision: AgentDecisionCreate,
) -> Dict[str, Any]:
    now = _now()
    if decision.agent_role == "client_requirement_agent":
        field = "agent_requirement_assessment"
        tool = "persist_requirement_findings"
        payload = {
            "missing_fields": decision.metadata.get("missing_fields", []),
            "requirement_id": _clean(decision.metadata.get("requirement_id")),
            "decision": decision.decision,
            "confidence": decision.confidence,
            "updated_at": now,
        }
        update = {field: payload}
    else:
        field = "agent_outreach_plan"
        tool = "prepare_contextual_outreach"
        payload = {
            "plan": "clarify_missing_requirement_details" if decision.metadata.get("missing_fields") else "continue_existing_outreach_workflow",
            "missing_fields": decision.metadata.get("missing_fields", []),
            "requirement_id": _clean(decision.metadata.get("requirement_id")),
            "recipient_source": "stored_thread", "updated_at": now,
        }
        update = {field: payload}
    try:
        result = await _email_service_request(
            "PATCH", f"/internal/client-emails/{decision.entity_id}/agent-state", payload=update,
        )
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return {"success": False, "tool": tool, "status": "source_not_found"}
        logger.warning("Email agent-state update rejected: %s", exc.response.status_code)
        return {"success": False, "tool": tool, "status": "email_service_rejected"}
    except httpx.HTTPError:
        logger.exception("Email agent-state update failed")
        return {"success": False, "tool": tool, "status": "email_service_unavailable"}
    return {"success": bool(result.get("updated")), "tool": tool,
            "status": "context_persisted" if result.get("updated") else "source_not_found"}


async def _execute_commercial_findings(
    db: AsyncIOMotorDatabase, decision: AgentDecisionCreate,
) -> Dict[str, Any]:
    now = _now()
    try:
        result = await _requirements_service_request(
            "PATCH",
            f"/by-id/{decision.entity_id}/email-workflow-state",
            payload={"set": {
                "agent_commercial_findings": {
                "missing_inputs": [key for key in ("budget", "dates") if not decision.metadata.get(key)],
                "decision": decision.decision,
                "updated_at": now,
                }
            }},
        )
    except Exception as exc:
        logger.warning("Requirement commercial findings update failed for %s: %s", decision.entity_id, type(exc).__name__)
        return {"success": False, "tool": "persist_commercial_findings", "status": "requirement_service_unavailable"}
    return {"success": bool(result.get("updated")), "tool": "persist_commercial_findings",
            "status": "findings_persisted" if result.get("updated") else "requirement_not_found"}


async def _execute_exception_record(
    db: AsyncIOMotorDatabase, decision: AgentDecisionCreate,
) -> Dict[str, Any]:
    source_id = _clean(decision.metadata.get("source_decision_id"))
    now = _now()
    if settings.AGENT_ROLE:
        result = await _agent_control_state("POST", "/decisions/record-exception", payload={
            "source_decision_id": source_id,
            "source_role": _clean(decision.metadata.get("source_role")),
            "failed_tool": _clean(decision.metadata.get("tool")),
            "failure_status": _clean(decision.metadata.get("failure_status")),
        })
        matched = bool(result.get("updated"))
        return {"success": matched, "tool": "record_retryable_failure",
                "status": "retry_scheduled" if matched else "source_failure_resolved"}
    result = await db["agent_decisions"].update_one(
        {"decision_id": source_id, "status": "execution_failed"},
        {"$set": {
            "exception_agent": {
                "status": "retry_scheduled",
                "source_role": _clean(decision.metadata.get("source_role")),
                "failed_tool": _clean(decision.metadata.get("tool")),
                "failure_status": _clean(decision.metadata.get("failure_status")),
                "updated_at": now,
            },
            "retry_after": now,
            "updated_at": now,
        }},
    )
    matched = getattr(result, "matched_count", 0)
    return {"success": bool(matched), "tool": "record_retryable_failure",
            "status": "retry_scheduled" if matched else "source_failure_resolved"}


async def _execute_agent_action(
    db: AsyncIOMotorDatabase,
    candidate: AgentDecisionCreate,
    decision: Dict[str, Any],
    *,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """Execute one allowlisted domain tool with an atomic durable claim."""
    if _requires_human(candidate.action, candidate.confidence, candidate.requires_human):
        return {"success": True, "status": "pending_payment_approval", "approval_required": True,
                "tool": "create_payment_approval_gate"}
    tool = ACTION_TOOL.get(candidate.action)
    if not tool:
        return {"success": False, "status": "action_not_allowlisted", "tool": ""}
    if tool not in AGENT_TOOLS.get(candidate.agent_role, []):
        return {"success": False, "status": "role_tool_not_allowlisted", "tool": tool}
    if dry_run:
        return {"success": True, "dry_run": True, "status": "would_execute", "tool": tool}
    decision_id = _clean(decision.get("decision_id"))
    now = _now()
    if settings.AGENT_ROLE:
        claim_result = await _agent_control_state("POST", f"/decisions/{decision_id}/claim", payload={
            "lease_minutes": EXECUTION_LEASE_MINUTES,
        })
        did_claim = bool(claim_result.get("claimed"))
        attempts = _safe_int(claim_result.get("execution_attempts"), 0)
    else:
        claimed = await db["agent_decisions"].update_one(
            {"decision_id": decision_id, "$or": [
                {"status": "planned"},
                {"status": "execution_failed", "next_retry_at": {"$not": {"$gt": now}}},
                {"status": "executing",
                 "execution_started_at": {"$not": {"$gt": now - timedelta(minutes=EXECUTION_LEASE_MINUTES)}}},
            ]},
            {"$set": {"status": "executing", "execution_started_at": now, "updated_at": now},
             "$inc": {"execution_attempts": 1}},
        )
        did_claim = bool(getattr(claimed, "modified_count", 0))
        attempts = _safe_int(decision.get("execution_attempts"), 0) + 1
    if not did_claim:
        return {"success": True, "status": "already_claimed_or_complete", "tool": tool}
    # Every claim counts as an attempt, so a worker that died mid-action has
    # already used one when its expired lease is reclaimed.
    try:
        if attempts > EXECUTION_MAX_ATTEMPTS:
            result = {"success": False, "tool": tool, "status": "execution_lease_expired",
                      "error": "Execution lease expired after the final attempt"}
        elif candidate.action == "send_reminder":
            result = await _queue_interview_notice(candidate)
        elif candidate.action == "record_toc_quality":
            result = await _execute_toc_quality_audit(db, candidate)
        elif candidate.action == "profile_evidence_ready":
            result = await _execute_resume_evidence(db, candidate)
        elif candidate.action == "activate_trainer_profile":
            result = await _execute_trainer_activation(db, candidate)
        elif candidate.action == "prepare_travel_options":
            result = await _execute_travel_options(db, candidate)
        elif candidate.action == "execute_booking_with_phonepe":
            result = await _execute_booking_with_phonepe(db, candidate)
        elif candidate.action in {"refresh_trainer_matches", "rank_existing_matches"}:
            result = await _execute_matching_tool(db, candidate)
        elif candidate.action == "calculate_commercial_summary":
            result = await _execute_commercial_summary(db, candidate)
        elif candidate.action in {"record_requirement_findings", "prepare_contextual_outreach"}:
            result = await _execute_requirement_or_outreach_context(db, candidate)
        elif candidate.action == "request_commercial_inputs":
            result = await _execute_commercial_findings(db, candidate)
        elif candidate.action == "record_retryable_failure":
            result = await _execute_exception_record(db, candidate)
        else:
            result = {"success": True, "tool": tool, "status": "decision_recorded"}
        status = "completed" if result.get("success") else "execution_failed"
    except Exception as exc:
        logger.exception("Agent tool %s failed for decision %s", tool, decision_id)
        result = {"success": False, "tool": tool, "status": "execution_failed", "error": str(exc)[:500]}
        status = "execution_failed"
    finished = _now()
    update = {"status": status, "action_execution": result, "execution_finished_at": finished, "updated_at": finished}
    if status == "execution_failed":
        update["last_error"] = _clean(result.get("error") or result.get("status"))[:500]
        if attempts >= EXECUTION_MAX_ATTEMPTS or result.get("status") in NON_RETRYABLE_EXECUTION_STATUSES:
            update["status"] = "execution_abandoned"
            update["next_retry_at"] = None
        else:
            update["next_retry_at"] = finished + _backoff(EXECUTION_RETRY_MINUTES, attempts)
    if settings.AGENT_ROLE:
        await _agent_control_state("PATCH", f"/decisions/{decision_id}", payload={"set": update})
    else:
        await db["agent_decisions"].update_one({"decision_id": decision_id}, {"$set": update})
    return result


@router.get("/roles")
async def list_agent_roles():
    return {"success": True, "roles": [{"role": key, "description": value} for key, value in AGENT_ROLES.items()]}


@router.get("/tools")
async def list_agent_tools():
    return {"success": True, "tools": [
        {"agent_role": role, "tools": [{"name": name, "actions": [action for action, tool in ACTION_TOOL.items() if tool == name]}
                                         for name in names]}
        for role, names in AGENT_TOOLS.items()
    ], "payment_approval_actions": sorted(PAYMENT_APPROVAL_ACTIONS)}


@router.post("/decisions")
async def create_agent_decision(payload: AgentDecisionCreate, db: AsyncIOMotorDatabase = Depends(get_db)):
    return {"success": True, "decision": await _log_decision(db, payload)}


@router.get("/decisions")
async def list_agent_decisions(
    entity_type: Optional[str] = Query(None),
    entity_id: Optional[str] = Query(None),
    agent_role: Optional[str] = Query(None),
    orchestration_id: Optional[str] = Query(None),
    requires_human: Optional[bool] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    query: Dict[str, Any] = {}
    if entity_type:
        query["entity_type"] = entity_type
    if entity_id:
        query["entity_id"] = entity_id
    if agent_role:
        query["agent_role"] = agent_role
    if orchestration_id:
        if not re.fullmatch(r"ORC-[A-F0-9]{12}", orchestration_id):
            raise HTTPException(400, "Invalid orchestration ID")
        query["orchestration_id"] = orchestration_id
    if requires_human is not None:
        query["requires_human"] = requires_human
    items = await db["agent_decisions"].find(query, {"_id": 0}).sort("created_at", -1).limit(limit).to_list(limit)
    return {"success": True, "decisions": items, "count": len(items)}


@router.post("/run")
@router.post("/agents/{agent_role}/run")
async def run_agent_orchestrator(
    limit: int = Query(25, ge=1, le=100),
    dry_run: bool = Query(False),
    orchestration_id: Optional[str] = Query(None),
    agent_role: Optional[str] = None,
    internal_token: Optional[str] = Header(None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    if orchestration_id and not re.fullmatch(r"ORC-[A-F0-9]{12}", orchestration_id):
        raise HTTPException(400, "Invalid orchestration ID")
    configured_role = settings.AGENT_ROLE
    if configured_role:
        expected_token = settings.INTERNAL_SERVICE_TOKEN
        if not expected_token or not internal_token or not hmac.compare_digest(internal_token, expected_token):
            raise HTTPException(401, "Invalid internal service token")
        if agent_role and agent_role != configured_role:
            raise HTTPException(404, f"This worker only runs {configured_role}")
        agent_role = configured_role
    elif agent_role and agent_role not in AGENT_ROLES:
        raise HTTPException(404, f"Unknown agent role: {agent_role}")
    decisions: List[Dict[str, Any]] = []
    needs_client_emails = not agent_role or agent_role in {"client_requirement_agent", "outreach_agent"}
    needs_requirements = not agent_role or agent_role in {"commercial_agent", "trainer_matching_agent"}
    needs_interviews = not agent_role or agent_role == "interview_scheduling_agent"
    needs_tocs = not agent_role or agent_role == "curriculum_toc_agent"
    needs_resume_uploads = not agent_role or agent_role == "resume_evidence_agent"
    needs_travel_tasks = not agent_role or agent_role in {"travel_logistics_agent", "payment_control_agent"}
    needs_failed_decisions = not agent_role or agent_role == "exception_review_agent"

    async def empty_rows():
        return []

    if needs_client_emails:
        try:
            email_response = await _email_service_request(
                "GET", "/internal/agent-candidates", params={"kind": "client_emails", "limit": limit},
            )
            client_emails_query = email_response.get("emails") or []
        except Exception as exc:
            logger.warning("Email candidates unavailable to agent runtime: %s", type(exc).__name__)
            client_emails_query = []
    else:
        client_emails_query = []
    if needs_requirements:
        try:
            requirement_response = await _requirements_service_request(
                "GET", "/agent-candidates", params={"limit": limit},
            )
            requirements_query = requirement_response.get("requirements") or []
        except Exception as exc:
            logger.warning("Requirement candidates unavailable to agent runtime: %s", type(exc).__name__)
            requirements_query = []
    else:
        requirements_query = []
    if needs_interviews:
        try:
            interview_response = await _email_service_request(
                "GET", "/internal/agent-candidates", params={"kind": "interviews", "limit": limit},
            )
            interviews_query = interview_response.get("interviews") or []
        except Exception as exc:
            logger.warning("Interview email candidates unavailable to agent runtime: %s", type(exc).__name__)
            interviews_query = []
    else:
        interviews_query = []
    if needs_tocs:
        try:
            toc_response = await _curriculum_service_request(
                "GET", "/internal/agent-candidates", params={"limit": limit},
            )
            tocs_query = toc_response.get("tocs") or []
        except Exception as exc:
            logger.warning("Curriculum candidates unavailable to agent runtime: %s", type(exc).__name__)
            tocs_query = []
    else:
        tocs_query = []
    if needs_resume_uploads:
        try:
            resume_response, application_response = await asyncio.gather(
                _resume_evidence_service_request(
                    "GET", "/internal/agent-candidates", params={"limit": limit},
                ),
                _trainer_service_request(
                    "GET", "/api/v1/trainers/internal/agent-candidates", params={"limit": limit},
                ),
            )
            resume_uploads_query = resume_response.get("uploads") or []
            trainer_applications_query = application_response.get("applications") or []
        except Exception as exc:
            logger.warning("Resume or trainer candidates unavailable to agent runtime: %s", type(exc).__name__)
            resume_uploads_query = []
            trainer_applications_query = []
    else:
        resume_uploads_query = []
        trainer_applications_query = []
    if needs_travel_tasks:
        try:
            travel_response = await _travel_service_request(
                "GET",
                "/booking-tasks",
                params={"status": "awaiting_finance_approval,ready_to_book,booking_in_progress", "limit": limit},
            )
            travel_tasks_query = travel_response.get("tasks") or []
        except Exception as exc:
            logger.warning("Travel task list unavailable to agent runtime: %s", type(exc).__name__)
            travel_tasks_query = []
    else:
        travel_tasks_query = []
    if needs_failed_decisions and settings.AGENT_ROLE:
        failed_result = await _agent_control_state("GET", "/decisions/failed", params={"limit": limit})
        failed_decisions_query = failed_result.get("decisions") or []
    elif needs_failed_decisions:
        failed_decisions_query = db["agent_decisions"].find(
            {"status": "execution_failed", "agent_role": {"$ne": "exception_review_agent"}},
            {"_id": 0, "decision_id": 1, "agent_role": 1, "entity_type": 1, "entity_id": 1,
             "status": 1, "action_execution": 1},
        ).sort("updated_at", 1).limit(limit).to_list(limit)
    else:
        failed_decisions_query = empty_rows()
    client_emails, interviews, toc_records, resume_uploads, trainer_applications, failed_decisions = await asyncio.gather(
        client_emails_query, interviews_query,
        tocs_query, resume_uploads_query, trainer_applications_query, failed_decisions_query,
    )
    requirement_ids = [item["requirement_id"] for item in requirements if item.get("requirement_id")]
    by_requirement: Dict[str, Dict[str, Any]] = {}
    if requirement_ids and (not agent_role or agent_role == "trainer_matching_agent"):
        try:
            shortlist_response = await _trainer_service_request(
                "POST", "/api/v1/shortlists/internal/by-requirements",
                payload={"requirement_ids": requirement_ids[:200]},
            )
            raw_shortlists = shortlist_response.get("shortlists") or {}
            if isinstance(raw_shortlists, dict):
                by_requirement = {str(key): value for key, value in raw_shortlists.items() if isinstance(value, dict)}
        except Exception as exc:
            logger.warning("Trainer shortlist candidates unavailable to agent runtime: %s", type(exc).__name__)

    candidates: List[Optional[AgentDecisionCreate]] = []
    candidates.extend(_client_decision(item) for item in client_emails)
    candidates.extend(_commercial_decision(item) for item in requirements)
    candidates.extend(_interview_decision(item) for item in interviews)
    candidates.extend(_matching_decision(item, by_requirement.get(item.get("requirement_id"), {})) for item in requirements)
    candidates.extend(_outreach_decision(item) for item in client_emails)
    candidates.extend(_toc_quality_decision(item) for item in toc_records)
    candidates.extend(await asyncio.gather(*(_resume_evidence_decision(item) for item in resume_uploads)))
    candidates.extend(await asyncio.gather(*(_trainer_application_decision(item) for item in trainer_applications)))
    candidates.extend(_travel_logistics_decision(item) for item in travel_tasks)
    candidates.extend(_payment_control_decision(item) for item in travel_tasks)
    candidates.extend(_exception_decision(item) for item in failed_decisions)
    candidates = _select_agent_candidates(candidates, agent_role)

    for candidate in candidates:
        if not candidate:
            continue
        if dry_run:
            decision = candidate.model_dump()
            decision["orchestration_id"] = orchestration_id
            decision["requires_human"] = _requires_human(candidate.action, candidate.confidence, candidate.requires_human)
            decision["status"] = "planned"
            decision["action_execution"] = await _execute_agent_action(db, candidate, decision, dry_run=True)
            decisions.append(decision)
            continue
        decision = await _log_decision(db, candidate, deduplicate=True, orchestration_id=orchestration_id)
        if decision:
            decision["action_execution"] = await _execute_agent_action(db, candidate, decision)
            if orchestration_id:
                decision["orchestration_id"] = orchestration_id
            decision["status"] = (
                "pending_payment_approval" if decision["action_execution"].get("approval_required")
                else "completed" if decision["action_execution"].get("success")
                else "execution_failed"
            )
            decisions.append(decision)

    await _attach_agentic_wording(db, decisions, dry_run, agent_role)

    return {
        "success": True,
        "orchestration_id": orchestration_id,
        "dry_run": dry_run,
        "agent_role": agent_role or "all",
        "generation_mode": await _generation_mode(db),
        "created": len(decisions) if not dry_run else 0,
        "previewed": len(decisions) if dry_run else 0,
        "would_execute": sum(
            decision.get("action_execution", {}).get("status") == "would_execute"
            for decision in decisions
        ) if dry_run else 0,
        "executed": sum(
            decision.get("action_execution", {}).get("success") is True
            and decision.get("action_execution", {}).get("approval_required") is not True
            for decision in decisions
        ) if not dry_run else 0,
        "execution_failed": sum(
            decision.get("action_execution", {}).get("success") is False
            for decision in decisions
        ) if not dry_run else 0,
        "pending_payment_approval": sum(
            decision.get("action_execution", {}).get("approval_required") is True
            for decision in decisions
        ),
        "decisions": decisions,
    }


async def _generation_mode(db: AsyncIOMotorDatabase) -> str:
    try:
        setting = await _requirements_service_request("GET", "/generation-mode")
    except Exception:
        return "template"
    mode = _clean(setting.get("generation_mode")).lower()
    return mode if mode in {"ai", "template"} else "template"


async def _pending_llm_decisions(db: AsyncIOMotorDatabase, agent_role: Optional[str] = None) -> List[Dict[str, Any]]:
    # Each role worker only backfills its own decisions, so ten workers do not
    # all pick the newest decision on the same tick.
    roles = [agent_role] if agent_role else list(AGENTIC_LLM_ROLES)
    if settings.AGENT_ROLE:
        try:
            response = await _agent_control_state("GET", "/decisions/pending-llm", params={
                "roles": ",".join(roles),
                "limit": AGENTIC_WORDING_BATCH_SIZE,
            })
            return response.get("decisions") or []
        except Exception:
            logger.warning("Could not load agent decisions that still need AI wording")
            return []
    try:
        cursor = db["agent_decisions"].find(
            {
                "agent_role": {"$in": roles},
                "metadata.llm": {"$exists": False},
                "metadata.llm_next_retry_at": {"$not": {"$gt": _now()}},
                "metadata.llm_attempts": {"$not": {"$gte": AGENTIC_WORDING_MAX_ATTEMPTS}},
            },
            {"_id": 0},
        ).sort("created_at", -1).limit(AGENTIC_WORDING_BATCH_SIZE)
        return await cursor.to_list(AGENTIC_WORDING_BATCH_SIZE)
    except Exception:
        logger.warning("Could not load agent decisions that still need AI wording")
        return []


async def _fetch_agentic_wording(decisions: List[Dict[str, Any]]) -> Dict[tuple, Dict[str, str]]:
    """Ask the application LLM for client, shortlist, and TOC notes."""
    compact = []
    for item in decisions[:AGENTIC_WORDING_BATCH_SIZE]:
        compact.append({
            "agent_role": item.get("agent_role"),
            "entity_id": item.get("entity_id"),
            "observation": item.get("observation"),
            "decision": item.get("decision"),
            "reason": item.get("reason"),
            "metadata": item.get("metadata") or {},
        })
    prompt = (
        "For each decision, write short operational notes from the supplied facts only. "
        "This covers every application agent: client requirements, trainer matching, outreach, "
        "commercials, interview scheduling, exception handling, curriculum/ToC quality, resume evidence, "
        "travel logistics, and payment controls. "
        "Return a JSON array. Each item must include agent_role, entity_id, client_text, "
        "shortlist_note, and toc_note. client_text is one client-facing sentence. "
        "shortlist_note explains the trainer shortlist or the operational next step. "
        "toc_note says whether a table of contents should be drafted from the known scope. "
        "Repeat only prices, dates, slots, and names that are already in the decision. "
        "Do not invent prices, dates, trainer names, selections, or attachments. "
        "Use an empty string when a note does not apply.\n"
        + json.dumps(compact, default=str)
    )
    url = settings.INTELLIGENCE_SERVICE_URL.rstrip("/") + "/api/v1/assistant/chat"
    try:
        async with httpx.AsyncClient(timeout=40) as client:
            response = await client.post(url, json={
                "messages": [{"role": "user", "content": prompt}],
                "system_prompt": "You draft grounded training-workflow notes. Return JSON only.",
                "max_tokens": 900,
                "temperature": 0.2,
            })
            response.raise_for_status()
            payload = response.json()
    except Exception as exc:
        logger.warning("Agentic AI wording unavailable: %s", exc)
        return {}
    if not payload.get("success"):
        return {}
    reply = str(payload.get("reply") or "")
    match = re.search(r"\[[\s\S]*\]", reply)
    if not match:
        return {}
    try:
        rows = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
    mapped: Dict[tuple, Dict[str, str]] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        mapped[(_clean(row.get("agent_role")), _clean(row.get("entity_id")))] = {
            "client_text": _clean(row.get("client_text"))[:1200],
            "shortlist_note": _clean(row.get("shortlist_note"))[:1200],
            "toc_note": _clean(row.get("toc_note"))[:1200],
            "provider": "llm",
        }
    return mapped


async def _attach_agentic_wording(
    db: AsyncIOMotorDatabase, decisions: List[Dict[str, Any]], dry_run: bool, agent_role: Optional[str] = None,
) -> None:
    """Use the LLM for client, shortlist, and TOC notes only when AI generation is on."""
    if await _generation_mode(db) != "ai":
        return
    targets = [item for item in decisions if item.get("agent_role") in AGENTIC_LLM_ROLES and not (item.get("metadata") or {}).get("llm")]
    if not dry_run:
        seen = {(item.get("agent_role"), item.get("entity_id"), item.get("decision_id")) for item in targets}
        for item in await _pending_llm_decisions(db, agent_role):
            key = (item.get("agent_role"), item.get("entity_id"), item.get("decision_id"))
            if key not in seen and not (item.get("metadata") or {}).get("llm"):
                targets.append(item)
                seen.add(key)
    targets = targets[:AGENTIC_WORDING_BATCH_SIZE]
    if not targets:
        return
    wording = await _fetch_agentic_wording(targets)
    for item in targets:
        note = wording.get((_clean(item.get("agent_role")), _clean(item.get("entity_id"))))
        metadata = dict(item.get("metadata") or {})
        if note:
            metadata["llm"] = note
            item["metadata"] = metadata
            if not dry_run and item.get("decision_id"):
                update = {"metadata": metadata, "updated_at": _now()}
                if settings.AGENT_ROLE:
                    await _agent_control_state("PATCH", f"/decisions/{item['decision_id']}", payload={"set": update})
                else:
                    await db["agent_decisions"].update_one(
                        {"decision_id": item["decision_id"]}, {"$set": update},
                    )
        else:
            # Persist the failure so the backlog query skips this decision
            # until its backoff passes instead of retrying it every tick.
            attempts = _safe_int(metadata.get("llm_attempts"), 0) + 1
            now = _now()
            marker = {
                "llm_status": "unavailable",
                "llm_attempts": attempts,
                "llm_next_retry_at": now + _backoff(AGENTIC_WORDING_RETRY_MINUTES, attempts),
            }
            metadata.update(marker)
            item["metadata"] = metadata
            if not dry_run and item.get("decision_id"):
                update = {f"metadata.{key}": value for key, value in marker.items()}
                update["updated_at"] = now
                if settings.AGENT_ROLE:
                    await _agent_control_state("PATCH", f"/decisions/{item['decision_id']}", payload={"set": update})
                else:
                    await db["agent_decisions"].update_one(
                        {"decision_id": item["decision_id"]}, {"$set": update},
                    )


async def _queue_interview_notice(candidate: AgentDecisionCreate) -> Dict[str, Any]:
    """Queue the existing due-only, idempotent scheduler task for safe reminders."""
    if not settings.INTERNAL_SERVICE_TOKEN:
        return {"success": False, "error": "internal_service_token_not_configured"}
    url = settings.SCHEDULER_SERVICE_URL.rstrip("/") + "/api/v1/scheduler/tasks/agent-interview-notices"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.post(url, headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN})
            response.raise_for_status()
            data = response.json()
        return {"success": True, "task_id": data.get("task_id"), "task_name": data.get("task_name")}
    except Exception as exc:
        logger.warning("Could not queue interview notice: %s", exc)
        return {"success": False, "error": "scheduler_unavailable"}


@router.get("/summary")
async def agent_summary(db: AsyncIOMotorDatabase = Depends(get_db)):
    by_role = []
    pipeline = [
        {"$group": {"_id": "$agent_role", "count": {"$sum": 1}, "review": {"$sum": {"$cond": ["$requires_human", 1, 0]}}}},
        {"$sort": {"count": -1}},
    ]
    async for row in db["agent_decisions"].aggregate(pipeline):
        by_role.append({"agent_role": row["_id"], "count": row["count"], "requires_human": row["review"]})
    total = sum(row["count"] for row in by_role)
    needs_review = sum(row["requires_human"] for row in by_role)
    recent = await db["agent_decisions"].find({}, {"_id": 0}).sort("created_at", -1).limit(10).to_list(10)
    return {"success": True, "total": total, "requires_human": needs_review, "by_role": by_role, "recent": recent}
