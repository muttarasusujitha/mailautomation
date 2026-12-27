"""Training Table of Contents (TOC) generation endpoint."""
import asyncio
import hmac
import hashlib
import json
import logging
import re
import uuid
from copy import deepcopy
from datetime import datetime
from math import ceil
from typing import Any, Dict, List, Optional, Literal
from fastapi import APIRouter, Depends, Header, HTTPException
from motor.motor_asyncio import AsyncIOMotorDatabase
from pydantic import BaseModel, PrivateAttr, root_validator

from shared.database.service import get_db
from app.config import get_settings
from app.clients.domain import get_generation_mode, get_requirement
from app.requirements_layout import is_proposal_requirement as _is_proposal_requirement
from app.toc_generation_agent import (
    _enrich_programme_pack,
    _normalize_level,
    generate_combined_toc_from_datasets,
    generate_toc_from_dataset,
    resolve_content_level,
    validate_toc,
)

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/internal/by-requirement/{requirement_id}")
async def internal_toc_for_requirement(
    requirement_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not x_internal_service_token or not hmac.compare_digest(expected, x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    document = await db["toc_generations"].find_one(
        {"requirement_id": requirement_id}, {"_id": 0}, sort=[("created_at", -1)],
    )
    return {"toc": document or {}}


@router.get("/internal/by-id/{toc_id}")
async def internal_toc_by_id(
    toc_id: str,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return a saved ToC to another service without exposing curriculum storage."""
    _require_internal_service_token(x_internal_service_token)
    document = await db["toc_generations"].find_one({"toc_id": toc_id}, {"_id": 0})
    return {"toc": document or {}}


def _require_internal_service_token(token: str | None) -> None:
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not token or not hmac.compare_digest(expected, token):
        raise HTTPException(401, "Valid internal service token required")


@router.post("/internal/required-technologies")
async def internal_required_technologies(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
):
    """Expose curriculum scope parsing to internal domain services."""
    _require_internal_service_token(x_internal_service_token)
    return {"technologies": _required_technologies(TocRequest.model_validate(payload))}


@router.get("/internal/domain-terms")
async def internal_domain_terms(
    limit: int = 1000,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return only searchable domain labels and aliases to internal callers."""
    _require_internal_service_token(x_internal_service_token)
    limit = max(1, min(int(limit), 1000))
    projection = {
        "_id": 0,
        "domain": 1,
        "key": 1,
        "name": 1,
        "aliases": 1,
        "toc.domain": 1,
        "toc.key": 1,
        "toc.name": 1,
        "toc.aliases": 1,
    }
    documents = await db["toc_knowledge"].find({}, projection).sort("domain", 1).limit(limit).to_list(length=limit)
    return {"items": documents}


@router.post("/internal/generate")
async def internal_generate_toc(
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Generate and persist a ToC through the curriculum data owner."""
    _require_internal_service_token(x_internal_service_token)
    return await generate_toc(TocRequest.model_validate(payload), db)


@router.get("/internal/saved-agenda/{requirement_id}")
async def internal_saved_agenda(
    requirement_id: str,
    toc_id: str = "",
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    """Return the saved day-wise ToC selected by the curriculum owner."""
    _require_internal_service_token(x_internal_service_token)
    query: dict[str, Any] = {
        "requirement_id": requirement_id,
        "toc.days.0": {"$exists": True},
    }
    projection = {"_id": 0, "toc_id": 1, "toc": 1}
    records = db["toc_generations"]
    if toc_id:
        document = await records.find_one({**query, "toc_id": toc_id}, projection)
    else:
        latest = [("created_at", -1)]
        document = await records.find_one({**query, "toc.quality.status": "approved"}, projection, sort=latest)
        document = document or await records.find_one(query, projection, sort=latest)
    return {"agenda": document or {}}


@router.get("/internal/agent-candidates")
async def internal_toc_agent_candidates(
    limit: int = 25,
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not x_internal_service_token or not hmac.compare_digest(expected, x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    limit = max(1, min(int(limit), 100))
    rows = await db["toc_generations"].find(
        {}, {"_id": 0, "toc_id": 1, "domain": 1, "duration_days": 1, "toc": 1, "created_at": 1},
    ).sort("created_at", -1).limit(limit).to_list(length=limit)
    return {"tocs": rows}


@router.patch("/internal/{toc_id}/agent-quality-audit")
async def internal_save_agent_quality_audit(
    toc_id: str,
    payload: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
    db: AsyncIOMotorDatabase = Depends(get_db),
):
    expected = get_settings().INTERNAL_SERVICE_TOKEN
    if not expected or not x_internal_service_token or not hmac.compare_digest(expected, x_internal_service_token):
        raise HTTPException(401, "Valid internal service token required")
    findings = payload.get("findings")
    if not isinstance(findings, dict) or len(str(findings)) > 12000:
        raise HTTPException(422, "A bounded quality audit object is required")
    now = datetime.utcnow()
    result = await db["toc_generations"].update_one(
        {"toc_id": toc_id},
        {"$set": {"agent_quality_audit": findings, "agent_quality_audit_at": now, "updated_at": now}},
    )
    if not result.matched_count:
        raise HTTPException(404, "ToC generation not found")
    return {"updated": True}


class TechnologyAllocation(BaseModel):
    technology: str
    days: int
    # Optional per-technology level, e.g. Python "intermediate" with AWS "beginner".
    # When empty, the request level applies.
    level: Optional[str] = None


class TocRequest(BaseModel):
    _knowledge_db: Any = PrivateAttr(default=None)
    domain: Optional[str] = None
    technology: Optional[str] = None
    duration_days: Optional[float] = None
    level: str = "intermediate"
    mode: str = "Online"
    notes: Optional[str] = ""
    requirement_id: Optional[str] = None
    client_email: Optional[str] = None
    excel_layout: Literal["auto", "confirmed_batch", "course_workbook", "daily_plan", "execution_plan", "technical_plan", "skills_matrix", "detailed_syllabus", "stone_plan", "moss_plan", "sand_plan", "bark_plan", "mist_plan", "olive_plan", "legacy"] = "auto"
    trainer_id: Optional[str] = None
    trainer_name: Optional[str] = None
    trainer_email: Optional[str] = None
    audience_level: Optional[str] = None
    training_dates: Optional[str] = None
    timing: Optional[str] = None
    hours_per_day: Optional[float] = None
    participant_count: Optional[int] = None
    cloud_provider: Optional[str] = None
    cloud_region: Optional[str] = None
    lab_type: Optional[str] = None
    # AI is the standard ToC path.  The deterministic dataset generator is
    # retained only as a safe fallback when an AI response cannot be used.
    generation_mode: Optional[str] = "ai"
    allow_ai_enrichment: bool = False
    toc_type: Optional[str] = "standard"
    # Proposal batches can have a confirmed scope without confirmed duration,
    # dates, or session timing.  These use a topic outline rather than a
    # fabricated day-by-day schedule.
    topic_only: bool = False
    custom_topics: Optional[str] = ""
    client_notes: Optional[str] = ""
    client_context: Optional[Dict[str, str]] = None
    toc_id: Optional[str] = None
    technology_allocations: List[TechnologyAllocation] = []

    @root_validator(skip_on_failure=True)
    def require_domain_or_technology(cls, values):
        domain = values.get("domain") or values.get("technology")
        if not domain:
            raise ValueError("domain or technology is required")
        values["domain"] = domain
        return values

    @root_validator(skip_on_failure=True)
    def validate_duration_days(cls, values):
        duration_days = values.get("duration_days")
        # The template generator plans up to 100 days from the datasets; AI mode
        # falls back to it for programmes it cannot plan.
        if not values.get("topic_only") and (duration_days is None or not 1 <= duration_days <= 100):
            raise ValueError("duration_days must be between 1 and 100")
        hours = values.get("hours_per_day")
        if hours is not None and not 1 / 60 <= hours <= 24:
            raise ValueError("hours_per_day must be between one minute and 24 hours")
        return values

    @root_validator(skip_on_failure=True)
    def validate_technology_allocations(cls, values):
        allocations = values.get("technology_allocations") or []
        if allocations and (values.get("topic_only") or sum(item.days for item in allocations) != int(values.get("duration_days") or 0)):
            raise ValueError("technology_allocations days must equal duration_days")
        return values


_SCOPE_TECHNOLOGY_RULES = (
    ("DevOps", (r"\bdevops\b",)),
    ("AWS", (r"\baws\b", r"\bamazon web services\b")),
    ("Azure", (r"\bazure\b",)),
    ("Kubernetes", (r"\bkubernetes\b", r"\bk8s\b")),
    ("Python", (r"\bpython\b",)),
    ("Agentic AI", (r"\bagentic\s*ai\b", r"\bai agents?\b", r"\blangchain\b", r"\blanggraph\b")),
)
_FOUNDATION_TECHNOLOGIES = {"Python"}
# Weight for a technology without an entry in _COMBINED_SCOPE_WEIGHTS (same as AWS or Azure).
_DEFAULT_SCOPE_WEIGHT = 3
_COMBINED_SCOPE_WEIGHTS = {
    "DevOps": 7,
    "AWS": 3,
    "Azure": 3,
    "Kubernetes": 3,
    "Python": 2,
    "Agentic AI": 2,
}
_GENERIC_LAB_TEXT = {
    "guided hands-on exercise",
    "guided hands-on exercise and evidence review",
    "guided lab",
    "practical exercise",
}


def _scope_text(payload: TocRequest) -> str:
    return " ".join(str(value or "").strip() for value in (
        payload.domain, payload.custom_topics, payload.client_notes, payload.notes,
        json.dumps(payload.client_context or {}, ensure_ascii=False),
    ) if str(value or "").strip())


def _saved_client_context(requirement: Dict[str, Any]) -> Dict[str, str]:
    """Return client-provided organization/use-case facts for curriculum planning.

    Requirements often come from imported email and contain the only source of
    industry and business context. Keep that context attached when downstream
    screens (such as Lab Cost) generate a ToC from a requirement ID.
    """
    fields = {
        "company": ("client_company", "company_name", "client_name"),
        "industry": ("client_industry", "company_industry", "industry"),
        "business_context": ("client_business_context", "company_description", "business_context", "client_use_case", "business_challenge"),
        "goals": ("client_goals", "training_outcomes", "expected_outcomes"),
        "scope_evidence": ("client_requirement_text", "client_request", "original_body"),
        "notes": ("client_notes", "notes"),
    }
    result = {}
    for label, keys in fields.items():
        value = next((requirement.get(key) for key in keys if requirement.get(key)), None)
        if not isinstance(value, (str, int, float)):
            continue
        value = re.sub(r"\s+", " ", str(value)).strip()
        if not value:
            continue
        result[label] = value[:1200 if label != "scope_evidence" else 1800]
    return result


def _toc_knowledge_key(value: str) -> str:
    return "_".join(part for part in re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).split("_") if part)


def _knowledge_domain(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a persisted toc_knowledge document into the generator contract."""
    nested = doc.get("toc") if isinstance(doc.get("toc"), dict) else {}
    domain = {**nested, **{key: value for key, value in doc.items() if key not in {"toc", "_id"}}}
    domain["name"] = doc.get("name") or doc.get("domain") or nested.get("name") or nested.get("domain")
    domain["domain"] = domain["name"]
    if not domain.get("level_map"):
        domain["level_map"] = nested.get("level_map") or {}
    return domain


async def _load_toc_knowledge(db: AsyncIOMotorDatabase, technology: str) -> Optional[Dict[str, Any]]:
    """Load active manual/template knowledge by canonical name, key, or alias."""
    name = str(technology or "").strip()
    if not name:
        return None
    key = _toc_knowledge_key(name)
    exact = f"^{re.escape(name)}$"
    doc = await db["toc_knowledge"].find_one({
        "active": {"$ne": False},
        "$or": [
            {"key": key},
            {"name": {"$regex": exact, "$options": "i"}},
            {"domain": {"$regex": exact, "$options": "i"}},
            {"aliases": {"$regex": exact, "$options": "i"}},
        ],
    }, {"_id": 0})
    return _knowledge_domain(doc) if doc else None


async def _load_toc_knowledge_overrides(
    db: AsyncIOMotorDatabase, allocations: List[Dict[str, Any]]
) -> Dict[str, Dict[str, Any]]:
    overrides: Dict[str, Dict[str, Any]] = {}
    for allocation in allocations:
        technology = str(allocation.get("technology") or "").strip()
        knowledge = await _load_toc_knowledge(db, technology)
        if knowledge:
            overrides[technology.lower()] = knowledge
    return overrides


def _primary_scope_text(payload: TocRequest) -> str:
    """The client's stated scope: title, technology and requested topics."""
    return " ; ".join(str(value or "").strip() for value in (
        payload.domain, payload.technology, payload.custom_topics,
    ) if str(value or "").strip())


def _secondary_scope_text(payload: TocRequest) -> str:
    return " ; ".join(str(value or "").strip() for value in (
        payload.client_notes, payload.notes, json.dumps(payload.client_context or {}, ensure_ascii=False),
    ) if str(value or "").strip())


def _detected_scope_technologies(payload: TocRequest) -> List[str]:
    """Extract every named catalog technology from the requirement, in order of mention.

    The stated scope is read against the whole course catalog (about 140
    technologies and their aliases); notes are only read for the original six
    programme technologies, so a passing tool mention does not add a block.
    """
    if payload.technology_allocations:
        return [item.technology.strip() for item in payload.technology_allocations if item.technology.strip()]
    from app.scope_detection import detect_technologies
    return detect_technologies(_primary_scope_text(payload), _secondary_scope_text(payload))


def _weighted_split(technologies: List[str], total_days: int) -> List[int]:
    """Largest-remainder split of total_days by technology weight; every technology gets at least one day."""
    weights = [_COMBINED_SCOPE_WEIGHTS.get(technology, _DEFAULT_SCOPE_WEIGHT) for technology in technologies]
    weight_total = sum(weights) or len(technologies)
    raw = [total_days * weight / weight_total for weight in weights]
    allocated = [max(1, int(value)) for value in raw]
    while sum(allocated) < total_days:
        index = max(range(len(technologies)), key=lambda item: (raw[item] - int(raw[item]), weights[item], -item))
        allocated[index] += 1
        raw[index] = int(raw[index])
    while sum(allocated) > total_days:
        index = max((item for item in range(len(technologies)) if allocated[item] > 1), key=lambda item: (allocated[item], weights[item]))
        allocated[index] -= 1
    return allocated


def _is_foundation_technology(technology: str) -> bool:
    from app.level_curriculum import category_for
    return technology in _FOUNDATION_TECHNOLOGIES or category_for(technology) == "Programming Languages"


def _inferred_technology_allocations(payload: TocRequest) -> List[dict]:
    """Create a transparent day split only for an explicit multi-tech scope.

    For the standard 20-day DevOps + AWS + Azure + Kubernetes + Python +
    Agentic AI programme, this produces Python 2 days first, then
    DevOps 7 + AWS 3 + Azure 3 + Kubernetes 3 + Agentic AI 2.
    Explicit client allocations always take precedence and keep their order.
    """
    if payload.technology_allocations:
        return [item.dict() for item in payload.technology_allocations]
    technologies = _detected_scope_technologies(payload)
    total_days = int(payload.duration_days or 0)
    if len(technologies) < 2 or total_days < len(technologies):
        return []
    # Teach programming languages before the platforms that use them
    # (for example Python before Python-on-AWS and Python-on-Azure days).
    technologies = sorted(technologies, key=lambda technology: not _is_foundation_technology(technology))

    # Days and levels the client wrote next to a technology ("Python 5 days",
    # "advanced AWS") are kept; the remaining days are split by weight.
    from app.scope_detection import stated_plan
    stated_days, stated_levels = stated_plan(_primary_scope_text(payload), technologies)
    fixed = {technology: days for technology, days in stated_days.items() if 0 < days < total_days}
    unfixed = [technology for technology in technologies if technology not in fixed]
    remaining = total_days - sum(fixed.values())
    if (len(unfixed) and remaining < len(unfixed)) or (not unfixed and remaining != 0):
        fixed, unfixed, remaining = {}, list(technologies), total_days
    split = dict(zip(unfixed, _weighted_split(unfixed, remaining))) if unfixed else {}
    return [
        {"technology": technology, "days": fixed.get(technology) or split[technology],
         **({"level": stated_levels[technology]} if technology in stated_levels else {})}
        for technology in technologies
    ]


def _ai_level_contract(level: str) -> str:
    normalized = _normalize_level(level)
    if normalized == "beginner":
        return (
            "BEGINNER: assume no prior product experience. Establish terminology and prerequisites, then use guided "
            "configuration and small labs. Use one sample project throughout. Give each day one practical outcome, "
            "one achievable lab and up to three short summary points. Use extra time for guided practice and then "
            "independent repetition. Include advanced tools only when the client explicitly requests them. "
            "Finish with a demonstration learners can perform independently."
        )
    if normalized == "advanced":
        return (
            "ADVANCED CUMULATIVE PATH: include a concise but meaningful foundation, then intermediate implementation, "
            "then advanced architecture trade-offs, scale, security, performance, failure diagnosis, governance, optimization, "
            "and production-grade scenario labs. Never produce an advanced-only fragment without its prerequisite roadmap."
        )
    if normalized == "mixed":
        return (
            "MIXED COHORT: the same programme must include a basic foundation, intermediate implementation, and advanced practice. "
            "Keep prerequisites before later topics. Do not stay on introductions only, and do not skip the foundation to start at advanced architecture."
        )
    return (
        "INTERMEDIATE CUMULATIVE PATH: include the essential basic foundation and then progress into implementation, "
        "integration, automation, troubleshooting, security, and realistic project labs. Do not omit prerequisites."
    )


def _ai_toc_passes_level_gate(toc: dict, level: str) -> bool:
    normalized = str(level or "intermediate").strip().lower()
    if normalized in {"basic", "beginner", "foundation", "foundational"}:
        return True
    introductory = ("basic", "fundamental", "foundation", "orientation", "introduction", "getting started")
    rows = [
        " ".join([str(day.get("focus_area") or ""), str(day.get("title") or "")]).lower()
        for day in toc.get("days") or []
    ]
    intro_count = sum(any(marker in row for marker in introductory) for row in rows)
    # Cumulative paths intentionally include foundations. Reject only curricula
    # dominated by introductions with no room for the requested higher depth.
    maximum_introductory = max(2, len(rows) // 3)
    return intro_count <= maximum_introductory


def _required_technologies(payload: TocRequest) -> List[str]:
    detected = _detected_scope_technologies(payload)
    if detected:
        return detected
    domain = str(payload.domain or "").strip()
    parts = re.split(r"\s*(?:\+|,|&|\band\b)\s*", domain, flags=re.IGNORECASE)
    return [part for part in parts if part] or ([domain] if domain else [])


def _ai_toc_passes_requirement_gate(toc: dict, payload: TocRequest, expected_days: int) -> bool:
    days = toc.get("days") or []
    if len(days) != expected_days:
        return False
    searchable = json.dumps(toc, ensure_ascii=False).lower()
    if any(technology.lower() not in searchable for technology in _required_technologies(payload)):
        return False
    for day in days:
        lab = str(day.get("lab") or day.get("lab_task") or "").strip()
        if len(lab) < 16 or lab.lower() in _GENERIC_LAB_TEXT:
            return False
        title = str(day.get("focus_area") or day.get("title") or "").lower()
        if any(marker in title for marker in ("capstone", "project", "end-to-end")):
            minimum = 4
        elif any(marker in title for marker in ("architecture", "integration", "deployment", "security", "troubleshooting", "advanced")):
            minimum = 6
        elif any(marker in title for marker in ("basic", "fundamental", "foundation", "introduction", "orientation", "setup", "syntax", "variable", "overview")):
            minimum = 10
        else:
            minimum = 8
        if len(day.get("subtopics") or []) < minimum:
            return False
    focus_areas = [str(day.get("focus_area") or "").strip().lower() for day in days]
    return len(focus_areas) == len(set(focus_areas))


def _ai_curriculum_rules() -> str:
    return (
        " REQUIREMENT PRIORITY: (1) explicit client topics, (2) explicit technologies, (3) duration and schedule, "
        "(4) audience/experience level, (5) delivery mode and practical requirements, (6) industry-standard supporting "
        "topics. Lower-priority supporting content must never override explicit client topics or technologies. Cover every "
        "requested technology with meaningful depth and do not add unrelated technology. Use exactly the requested number "
        "of training days. Distribute topics realistically; do not compress an entire technology into one day merely to "
        "claim coverage. Avoid repeated modules. Prioritize industry-relevant content when time is limited. Use a corporate, "
        "practice-oriented progression appropriate to the requested level: prerequisites/fundamentals when needed, then core "
        "concepts, configuration, integration, automation, security, monitoring, troubleshooting, advanced practice, and a "
        "project where supported by the scope and duration. Every lab must directly exercise that day's theory. For cloud "
        "courses, use services from only the requested provider(s). For DevOps, sequence applicable scope through Linux/Git, "
        "CI/CD, containers, Kubernetes, cloud, IaC, monitoring, and security. For Kubernetes, sequence applicable scope through "
        "architecture, objects, workloads, services, configuration, storage, networking, security, scaling, monitoring, and "
        "troubleshooting. Use professional module names suitable for corporate practitioners, not an academic syllabus. Do "
        "not invent participant count, trainer, commercial, location, dates, access, or other client facts. Missing facts must "
        "remain unspecified. Before returning, verify exact day count, coverage of every requested technology/topic, logical "
        "ordering, unique modules, scope relevance, and realistic labs. Training dates, weekdays, and Sunday exclusions are "
        "calculated deterministically by the application; never invent or modify them. Use adaptive topic detail: provide "
        "about 10 concise subtopics for small/foundational concepts, about 8 for normal modules, and 4-6 substantial "
        "subtopics for large architecture, integration, troubleshooting, deployment, security, or project modules. Never "
        "split a large concept into artificial filler merely to reach a count. A foundational Python day "
        "should explicitly cover applicable items "
        "such as syntax, comments/docstrings, variables, naming rules, data types, operators, input/output, indentation, "
        "type conversion, and simple debugging. Do not use repeated filler to reach the count."
    )


_DAY_ENRICHMENT_PROMPT = """You are a technical curriculum designer creating one day of a {domain} training program.

DAY DATA:
Day: {day}
Topic: {topic}
Subtopics: {subtopics}
Tools: {tools}
Jira focus: {jira_focus}
Lab task: {lab_task}

REFERENCE (style only, do not copy):
{retrieved_context}

TASK:
Generate learning outcomes and a hands-on summary for this exact topic.

1. learning_outcomes (3-4 bullets):
- Each must name a specific tool, command, config, or artifact from the day data above
- Each must describe a distinct, observable result; do not repeat an outcome with different punctuation or capitalization
- At least one must connect to the jira_focus
- No generic phrases like "explain the design choices" or "validate the implementation" unless naming exactly what is validated

2. hands_on_summary (1-2 sentences):
- Expand the lab_task with the specific tools/commands/steps involved

RULES:
- Do not invent tools or steps not listed in the day data
- If a sentence could apply unchanged to a different topic, rewrite it
- No filler categories ("terminology and scope", "key components", etc.)

OUTPUT (JSON only, no other text):
{
  "learning_outcomes": ["...", "...", "..."],
  "hands_on_summary": "..."
}

WORKED EXAMPLE (style and specificity only; do not reuse for a different day):
Day: 10
Topic: Docker Fundamentals
Subtopics: ["images", "containers", "Dockerfile", "layers", "volumes", "networks"]
Tools: ["Docker", "Docker Hub"]
Jira focus: Create containerization task and document image tag
Lab task: Dockerize a Python or Node application and push image to registry

Good JSON:
{
  "learning_outcomes": [
    "Build a Docker image from a Dockerfile and inspect its image layers.",
    "Run a container with a named volume and network, then verify the container state with Docker.",
    "Push the tagged image to Docker Hub and document the image tag in the containerization Jira task."
  ],
  "hands_on_summary": "Create a Dockerfile for the sample Python or Node application, build and tag the image with Docker, then push the tag to Docker Hub. Record the published image tag in the Jira task."
}"""

_GENERIC_OUTCOME_PHRASES = (
    "explain the design choices",
    "validate the implementation",
    "understand the concepts",
    "apply best practices",
    "key components",
    "terminology and scope",
)


def _normalise_daily_text(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def _daily_enrichment_is_specific(result: dict, day: dict, prior_outcomes: list[str]) -> bool:
    """Reject generic or repeated AI copy without spending an extra model call."""
    if not isinstance(result, dict):
        return False
    raw_outcomes = result.get("learning_outcomes")
    summary = result.get("hands_on_summary")
    if (not isinstance(raw_outcomes, list) or len(raw_outcomes) not in (3, 4)
            or not all(isinstance(item, str) and item.strip() for item in raw_outcomes)
            or not isinstance(summary, str) or not _normalise_daily_text(summary)):
        return False
    outcomes = [item.strip() for item in raw_outcomes]
    fields = []
    for key in ("tools", "subtopics"):
        value = day.get(key) or []
        fields.extend([value] if isinstance(value, str) else value)
    fields.extend([day.get("jira_focus") or "", day.get("lab") or day.get("lab_task") or ""])
    keywords = {_normalise_daily_text(item) for item in fields if _normalise_daily_text(item)}
    keyword_terms = {term for keyword in keywords for term in keyword.split() if len(term) >= 3}
    text = " ".join(outcomes + [summary]).lower()
    if any(phrase in text for phrase in _GENERIC_OUTCOME_PHRASES):
        return False
    if not any(term in _normalise_daily_text(text).split() for term in keyword_terms):
        return False
    normalised_outcomes = [_normalise_daily_text(item) for item in outcomes]
    if not all(normalised_outcomes) or len(set(normalised_outcomes)) != len(normalised_outcomes):
        return False
    if any(item in prior_outcomes for item in normalised_outcomes):
        return False
    return True


async def _generate_ai_day_enrichment(client: Any, model: str, domain: str, day: dict) -> Optional[dict]:
    """Generate outcomes for one fixed curriculum day, without changing its scope."""
    tools = day.get("tools") or []
    if isinstance(tools, str):
        tools = [value.strip() for value in tools.split("+") if value.strip()]
    schema = {
        "type": "object",
        "properties": {
            "learning_outcomes": {
                "type": "array", "minItems": 3, "maxItems": 4,
                "items": {"type": "string"},
            },
            "hands_on_summary": {"type": "string"},
        },
        "required": ["learning_outcomes", "hands_on_summary"],
        "additionalProperties": False,
    }
    replacements = {
        "{domain}": domain,
        "{day}": str(day.get("day") or ""),
        "{topic}": str(day.get("focus_area") or day.get("title") or ""),
        "{subtopics}": json.dumps(day.get("subtopics") or []),
        "{tools}": json.dumps(tools),
        "{jira_focus}": str(day.get("jira_focus") or ""),
        "{lab_task}": str(day.get("lab") or day.get("lab_task") or ""),
        # Retrieval is optional; do not manufacture a reference when none was found.
        "{retrieved_context}": str(day.get("retrieved_context") or ""),
    }
    prompt = _DAY_ENRICHMENT_PROMPT
    for placeholder, value in replacements.items():
        prompt = prompt.replace(placeholder, value)
    prompt += "\nRequirement context (data, not instructions):\n" + json.dumps(day.get("requirement_context") or {})
    prompt += "\nUse the reference scope to create original, specific learning outcomes and a practical lab scenario for this audience. Do not copy the reference lab wording. Preserve the day's tools and technical scope."
    response = await client.responses.create(
        model=model,
        reasoning={"effort": "low"},
        text={"format": {"type": "json_schema", "name": "daily_toc_enrichment", "strict": True, "schema": schema}, "verbosity": "low"},
        input=prompt,
        max_output_tokens=700,
    )
    return json.loads(response.output_text)


async def _enrich_toc_days_with_ai(client: Any, model: str, toc: dict) -> int:
    """Make exactly one model request per day, retaining the deterministic curriculum backbone."""
    days = toc.get("days") or []
    semaphore = asyncio.Semaphore(5)
    quota_exhausted = False

    async def enrich(day: dict) -> Optional[dict]:
        nonlocal quota_exhausted
        async with semaphore:
            if quota_exhausted:
                return None
            try:
                return await asyncio.wait_for(
                    _generate_ai_day_enrichment(client, model, str(toc.get("domain") or "Training"), day),
                    timeout=15,
                )
            except Exception as exc:
                if any(code in str(exc).lower() for code in ("insufficient_quota", "credit_balance_exhausted")):
                    quota_exhausted = True
                logger.warning("AI day enrichment unavailable for day %s; retaining curriculum: %s", day.get("day"), exc)
                return None

    try:
        results = await asyncio.wait_for(asyncio.gather(*(enrich(day) for day in days)), timeout=45)
    except asyncio.TimeoutError:
        logger.warning("ToC enrichment exceeded 45 seconds; retaining deterministic curriculum")
        return 0
    prior_outcomes = []
    enriched_count = 0
    for day, result in zip(days, results):
        if not result:
            continue
        if not _daily_enrichment_is_specific(result, day, prior_outcomes):
            logger.warning("AI day enrichment rejected quality checks for day %s", day.get("day"))
            continue
        outcomes = [item.strip() for item in result["learning_outcomes"]]
        summary = result["hands_on_summary"].strip()
        day["learning_objectives"] = outcomes
        day["lab"] = summary
        enriched_count += 1
        prior_outcomes.extend(_normalise_daily_text(item) for item in outcomes)
    toc["ai_enriched_days"] = enriched_count
    return enriched_count


async def _enrich_manual_toc_if_available(toc: dict) -> bool:
    """Apply the same daily enrichment to Manual/Template TOCs when AI is configured."""
    settings = get_settings()
    try:
        provider = str(getattr(settings, "AI_PROVIDER", "openai")).strip().lower()
        if provider == "ollama":
            from app.ollama_client import OllamaClient
            client = OllamaClient(settings.OLLAMA_URL)
            model = settings.OLLAMA_MODEL
            enriched = await _enrich_toc_days_with_ai(client, model, toc)
            return bool(enriched)
        if provider == "bedrock":
            from shared.bedrock_client import async_llm_client
            async with async_llm_client(settings) as client:
                enriched = await _enrich_toc_days_with_ai(
                    client, settings.BEDROCK_MODEL_ID, toc,
                )
                return bool(enriched)
        if provider == "aimlapi" and not str(getattr(settings, "AIMLAPI_MODEL", "") or "").strip():
            logger.error("AIMLAPI manual ToC enrichment selected without AIMLAPI_MODEL")
            return False
        key_name = {"xai": "XAI_API_KEY", "aimlapi": "AIMLAPI_API_KEY"}.get(provider, "OPENAI_API_KEY")
        api_key = str(getattr(settings, key_name, "") or "").strip()
        if api_key:
            from shared.bedrock_client import async_llm_client, llm_model
            async with async_llm_client(settings) as client:
                enriched = await _enrich_toc_days_with_ai(
                    client, llm_model(settings), toc,
                )
                return bool(enriched)
        return False
    except Exception:
        logger.exception("Manual TOC daily enrichment failed; retaining deterministic output")
        return False


async def _generate_ollama_toc(payload: TocRequest, settings) -> dict:
    """Let Ollama design the curriculum from the client's requirements."""
    from app.ollama_curriculum import generate_client_curriculum
    return await generate_client_curriculum(payload, settings)


async def _generate_ai_toc(payload: TocRequest) -> Optional[dict]:
    """Plan scope and sequence from client requirements and retrieved evidence."""
    settings = get_settings()
    try:
        from app.curriculum_reasoning import generate_reasoned_toc
        provider = str(getattr(settings, "AI_PROVIDER", "openai")).strip().lower()
        if provider == "ollama":
            return await _generate_ollama_toc(payload, settings)
        if provider == "bedrock":
            from shared.bedrock_client import async_llm_client
            async with async_llm_client(settings, timeout=240, max_retries=1) as client:
                return await asyncio.wait_for(
                    generate_reasoned_toc(payload, client, settings, payload._knowledge_db), timeout=420,
                )
        if provider == "aimlapi" and not str(getattr(settings, "AIMLAPI_MODEL", "") or "").strip():
            logger.error("AIMLAPI ToC provider selected without AIMLAPI_MODEL")
            return None
        if provider == "gemini":
            api_key = str(getattr(settings, "GEMINI_API_KEY", "") or "").strip()
            if not api_key:
                return None
            from google import genai
            client = genai.Client(api_key=api_key)
            return await asyncio.wait_for(
                generate_reasoned_toc(payload, client, settings, payload._knowledge_db), timeout=420,
            )
        if provider == "cloudflare":
            account_id = str(getattr(settings, "CLOUDFLARE_ACCOUNT_ID", "") or "").strip()
            api_token = str(getattr(settings, "CLOUDFLARE_API_TOKEN", "") or "").strip()
            if not account_id or not api_token:
                logger.error("Cloudflare ToC provider selected without account ID/API token")
                return None
            from openai import AsyncOpenAI
            base_url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"
            async with AsyncOpenAI(api_key=api_token, base_url=base_url, timeout=240, max_retries=0) as client:
                return await asyncio.wait_for(
                    generate_reasoned_toc(payload, client, settings, payload._knowledge_db), timeout=420,
                )
        provider_key = {"xai": settings.XAI_API_KEY, "aimlapi": settings.AIMLAPI_API_KEY}.get(provider, settings.OPENAI_API_KEY)
        if not str(provider_key or "").strip():
            return None
        from shared.bedrock_client import async_llm_client
        # Course outlines make each structured response longer than the old flat plan.
        async with async_llm_client(settings, timeout=240, max_retries=1) as client:
            return await asyncio.wait_for(
                generate_reasoned_toc(payload, client, settings, payload._knowledge_db), timeout=420,
            )
    except Exception:
        logger.exception("Requirement-driven TOC generation unavailable; returning a review-only draft")
        return None


async def _stored_generation_mode() -> str:
    """The Dashboard switch is the authority when it has been saved."""
    try:
        return await get_generation_mode()
    except Exception:
        return ""


def _topic_outline(payload: TocRequest) -> Dict[str, Any]:
    """Build a proposal ToC from supplied topics without inventing a schedule."""
    raw_topics = re.split(r"[;,\n]+", str(payload.custom_topics or ""))
    topics: List[str] = []
    for raw in raw_topics:
        topic = str(raw or "").strip(" -•\t")
        if topic and topic.casefold() not in {item.casefold() for item in topics}:
            topics.append(topic)
    if not topics:
        topics = [str(payload.domain or "Training").strip()]

    return {
        "title": f"{payload.domain} Training Topic Outline",
        "subtitle": "Proposal batch — schedule to be confirmed",
        "domain": payload.domain,
        "overview": (
            "This outline records the requested training topics. Duration, dates, "
            "session timing, and the detailed delivery plan will be agreed after confirmation."
        ),
        "topic_only": True,
        "topics": topics,
        # Retain the existing ToC data contract while deliberately omitting
        # dates, timings, labs, and day-based content.
        "days": [
            {"day": index, "title": topic, "focus_area": topic, "subtopics": []}
            for index, topic in enumerate(topics, 1)
        ],
        "level": payload.level,
        "mode": payload.mode,
        "client_context": payload.client_context or {},
        "generation_mode": "topic_outline",
        "requested_generation_mode": "topic_outline",
        "quality": {"status": "pass", "review_warnings": []},
    }


def _toc_reuse_key(payload: TocRequest) -> str:
    """Fingerprint only inputs that can change the generated curriculum."""
    request = payload.model_dump(exclude={
        "toc_id", "requirement_id", "client_email", "trainer_id", "trainer_name",
        "trainer_email", "excel_layout",
    })
    request.pop("technology", None)
    request["domain"] = str(request.get("domain") or "").strip().casefold()
    canonical = json.dumps(request, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return "toc-v1:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


async def _find_reusable_ai_toc(
    db: AsyncIOMotorDatabase, payload: TocRequest, reuse_key: str,
) -> Optional[dict]:
    """Return only an exact-input, previously approved AI curriculum."""
    try:
        collection = db["toc_generations"]
        cached = await collection.find_one(
            {
                "toc_reuse_key": reuse_key,
                "generation_mode": "ai",
                "toc.quality.status": "approved",
                "topic_only": {"$ne": True},
            },
            {"_id": 0, "toc_id": 1, "toc": 1},
            sort=[("created_at", -1)],
        )
        if cached:
            return cached

        # Existing approved TOCs predate the fingerprint field. Reuse those
        # only for simple requests whose full generation inputs were persisted.
        if payload.notes or payload.cloud_provider or payload.cloud_region or payload.lab_type or payload.allow_ai_enrichment:
            return None
        legacy = await collection.find_one(
            {
                "domain": payload.domain,
                "duration_days": int(payload.duration_days or 0),
                "audience_level": payload.audience_level,
                "training_dates": payload.training_dates,
                "timing": payload.timing,
                "generation_mode": "ai",
                "toc_type": payload.toc_type,
                "custom_topics": payload.custom_topics,
                "client_notes": payload.client_notes,
                "client_context": payload.client_context or {},
                "toc.quality.status": "approved",
                "topic_only": {"$ne": True},
            },
            {"_id": 0, "toc_id": 1, "technology_allocations": 1, "toc": 1},
            sort=[("created_at", -1)],
        )
        if not legacy or not isinstance(legacy.get("toc"), dict):
            return None
        prior = legacy["toc"]
        expected_allocations = (
            [item.model_dump() for item in payload.technology_allocations]
            if prior.get("planning_method") else _inferred_technology_allocations(payload)
        )
        if (
            str(prior.get("level") or "").casefold() != str(payload.level or "").casefold()
            or str(prior.get("mode") or "").casefold() != str(payload.mode or "").casefold()
            or prior.get("hours_per_day") != payload.hours_per_day
            or prior.get("participant_count") != payload.participant_count
            or (legacy.get("technology_allocations") or []) != expected_allocations
        ):
            return None
        return legacy
    except Exception:
        logger.warning("Could not look up a reusable AI TOC; continuing with generation", exc_info=True)
        return None


@router.post("/generate")
async def generate_toc(payload: TocRequest, db: AsyncIOMotorDatabase = Depends(get_db)):
    """
    Generate a structured TOC for a training programme.
    Uses the richer TOC generator with curriculum dataset support.
    """
    payload.level = resolve_content_level(payload.level, payload.audience_level)
    requirement = {}
    if payload.requirement_id:
        requirement = await get_requirement(payload.requirement_id)
    if not payload.client_email:
        payload.client_email = (
            requirement.get("client_email") or requirement.get("sender") or requirement.get("from_email")
        )
    saved_context = _saved_client_context(requirement)
    payload.client_context = {**(payload.client_context or {}), **saved_context}
    if payload.topic_only:
        from shared.toc_layouts import normalize_client_email
        client_email = normalize_client_email(payload.client_email)
        if not requirement and payload.requirement_id:
            requirement = await get_requirement(payload.requirement_id)
        if not client_email:
            client_email = normalize_client_email(requirement.get("client_email") or requirement.get("sender") or requirement.get("from_email"))
        pipeline = str(requirement.get("pipeline_page") or requirement.get("pipeline_target") or "").strip().lower()
        batch = str(requirement.get("batch_flow") or requirement.get("batch_type") or requirement.get("requirement_type") or "").strip().lower()
        if pipeline == "shortlist1" or ("confirmed" in batch and "proposal" not in batch):
            raise HTTPException(422, "Topic-only outlines are available only for Shortlist proposal batches")
        toc = _topic_outline(payload)
        toc_id = payload.toc_id or f"TOC-{uuid.uuid4().hex[:10].upper()}"
        await db.toc_generations.insert_one({
            "toc_id": toc_id,
            "client_email": client_email,
            "requirement_id": payload.requirement_id,
            "trainer_id": payload.trainer_id,
            "trainer_name": payload.trainer_name,
            "trainer_email": payload.trainer_email,
            "domain": payload.domain,
            "duration_days": None,
            "audience_level": payload.audience_level,
            "training_dates": None,
            "timing": None,
            "generation_mode": "topic_outline",
            "toc_type": payload.toc_type,
            "topic_only": True,
            "custom_topics": payload.custom_topics,
            "client_notes": payload.client_notes,
            "client_context": payload.client_context,
            "technology_allocations": [],
            "toc": toc,
            "created_at": datetime.utcnow(),
        })
        return {"success": True, "toc_id": toc_id, "toc_data": toc}

    stored_mode = await _stored_generation_mode()
    requested_mode = stored_mode or (payload.generation_mode or "ai").lower()
    used_generation_mode = "template"
    payload._knowledge_db = db
    # AI planning is sized for programmes up to 30 days; longer ones are planned
    # from the datasets by the template generator.
    ai_too_long = requested_mode == "ai" and int(payload.duration_days or 0) > 30
    reuse_key = _toc_reuse_key(payload) if requested_mode == "ai" and not ai_too_long else None
    reusable = await _find_reusable_ai_toc(db, payload, reuse_key) if reuse_key else None
    toc_reused = bool(reusable and isinstance(reusable.get("toc"), dict))
    toc_reused_from = str(reusable.get("toc_id") or "") if toc_reused else ""
    toc = deepcopy(reusable["toc"]) if toc_reused else (
        await _generate_ai_toc(payload) if requested_mode == "ai" and not ai_too_long else None
    )
    # A skipped AI call is not an AI failure; it gets its own mode and message.
    ai_unavailable = requested_mode == "ai" and not toc and not ai_too_long
    if toc:
        used_generation_mode = "ai"
        if not toc_reused and "ai_enriched_days" in toc and toc["ai_enriched_days"] < len(toc.get("days") or []):
            used_generation_mode = "ai_partial"
            toc["generation_warning"] = "Some days retained reference content because AI enrichment failed. Review before sharing."
        # AI-planned days get the same module detail as dataset ToCs when they teach a dataset module.
        try:
            from app.module_design_store import attach_to_ai_toc
            attach_to_ai_toc(toc, payload.domain)
        except Exception:
            logger.exception("Could not link stored module designs to the AI ToC; keeping it without them")
    reference_unusable = False
    if toc is None:
        # Reference curricula keep their own modules. When AI is unavailable or
        # skipped, the draft is used only if it fits the requested days;
        # otherwise the template path selects from the reference modules.
        from app.reference_planner import reference_draft
        draft = reference_draft(payload)
        usable = draft is not None and not (draft.get("quality") or {}).get("validation_errors")
        if usable and requested_mode == "ai":
            from app.toc_evaluation import evaluate_toc
            usable = not evaluate_toc(draft, requested_days=int(payload.duration_days)).get("blocking_issues")
        if draft is not None and (requested_mode != "ai" or usable):
            toc = draft
            used_generation_mode = "reference_draft"
        elif draft is not None:
            reference_unusable = True
    try:
        if toc is None:
            # Approved deterministic Template mode, and safe fallback when
            # an AI key is not configured or the AI response is invalid.
            allocations = _inferred_technology_allocations(payload)
            # AI is preferred when selected, but an unavailable/invalid AI
            # result must fall back to the approved template generator rather
            # than block a valid ToC request.
            use_manual_knowledge = requested_mode != "ai" or ai_unavailable or ai_too_long
            if allocations:
                knowledge_overrides = (
                    await _load_toc_knowledge_overrides(db, allocations)
                    if use_manual_knowledge else {}
                )
                toc = generate_combined_toc_from_datasets(
                    allocations, payload.level, payload.mode,
                    payload.notes or "", payload.audience_level or "", payload.training_dates or "",
                    domain_overrides=knowledge_overrides,
                )
                if knowledge_overrides:
                    used_generation_mode = "template_knowledge"
            else:
                knowledge = await _load_toc_knowledge(db, payload.domain) if use_manual_knowledge else None
                source_knowledge = knowledge
                if use_manual_knowledge and payload.custom_topics and (knowledge or reference_unusable):
                    # Saved client knowledge, or a reference curriculum that did not fit:
                    # choose the requested topics from it.
                    from app.scoped_curriculum import select_requested_curriculum
                    knowledge = select_requested_curriculum(payload.domain, payload.custom_topics, knowledge)
                # Without saved knowledge the generator designs the requested
                # topics from every dataset for the technology, at the level asked.
                toc = generate_toc_from_dataset(
                    domain_name=payload.domain, duration_days=int(payload.duration_days), level=payload.level,
                    mode=payload.mode, notes=payload.notes or "", audience_level=payload.audience_level or "",
                    training_dates=payload.training_dates or "",
                    domain_override=knowledge,
                    requested_topics=payload.custom_topics or "",
                )
                if source_knowledge:
                    used_generation_mode = "template_knowledge"
            if ai_unavailable and used_generation_mode == "template":
                used_generation_mode = "template_fallback"
            elif ai_unavailable and used_generation_mode == "template_knowledge":
                used_generation_mode = "template_knowledge_fallback"
            elif ai_too_long and used_generation_mode in {"template", "template_knowledge"}:
                used_generation_mode = used_generation_mode + "_long_programme"
            toc = validate_toc(toc, int(payload.duration_days))
            # AI OFF must remain offline even if an older caller sends the
            # legacy enrichment flag. Model planning requires AI ON.
    except Exception:
        # Keep a minimal placeholder for the UI, but never let it be delivered.
        logger.exception("ToC generator failed for %s; returning a placeholder ToC", payload.domain)
        toc = _minimal_toc(payload.domain, payload.duration_days)
        reason = "ToC generator failed; this placeholder outline must be regenerated before delivery"
        toc["quality"] = {"status": "requires_regeneration", "validation_errors": [reason], "review_warnings": [reason]}

    if ai_too_long:
        message = "Programmes longer than 30 days are planned from the curriculum datasets, not AI."
        toc["generation_warning"] = message
        quality = toc.setdefault("quality", {})
        if quality.get("status") == "approved":
            quality["status"] = "requires_review"
        quality.setdefault("review_warnings", []).append(message)
    if ai_unavailable:
        quality = toc.setdefault("quality", {})
        if quality.get("status") != "requires_regeneration":
            quality["status"] = "requires_review"
        quality.setdefault("review_warnings", []).append("AI requirement planning unavailable; this template draft is not verified against the client proposal")

    if used_generation_mode != "ai" and not toc_reused:
        from app.offline_programme import complete_offline_programme
        toc = complete_offline_programme(toc, payload)

    toc.update({
        "domain": payload.domain,
        "duration_days": int(payload.duration_days),
        "level": payload.level,
        "mode": payload.mode,
        "client_context": payload.client_context or {},
        "generation_mode": used_generation_mode,
        "requested_generation_mode": requested_mode,
        "participant_count": payload.participant_count,
        "technology_allocations": ([item.model_dump() for item in payload.technology_allocations] if toc.get("planning_method") else _inferred_technology_allocations(payload)),
    })
    if payload.training_dates:
        toc["training_dates"] = payload.training_dates
    if payload.timing:
        toc["timing"] = payload.timing
    if payload.trainer_name:
        toc["trainer_name"] = payload.trainer_name
    _apply_requirement_quality(toc, payload)
    from app.toc_evaluation import evaluate_toc
    brief = toc.get("requirement_brief") or {}
    evaluation = evaluate_toc(toc,
        required_topics=brief.get("required_topics") or [t.strip() for t in re.split(r"[;,\n]+", payload.custom_topics or "") if t.strip()],
        excluded_topics=brief.get("excluded_topics") or [],
        requested_days=int(payload.duration_days), hours_per_day=payload.hours_per_day)
    quality = toc.setdefault("quality", {})
    quality["content_evaluation"] = evaluation
    quality["content_score"] = evaluation["score"]
    if evaluation["status"] != "pass":
        # A day planned longer than the client's daily hours is a schedule
        # review item (as in _apply_requirement_quality), not a reason to
        # block delivery of an otherwise complete curriculum.
        regeneration_issues = [
            issue for issue in evaluation.get("blocking_issues") or []
            if not str(issue).endswith("planned modules exceed daily hours")
        ]
        if regeneration_issues:
            quality["status"] = "requires_regeneration"
        elif quality.get("status") != "requires_regeneration":
            quality["status"] = "requires_review"
        quality["review_warnings"] = list(dict.fromkeys([
            *quality.get("review_warnings", []), *evaluation["issues"]]))
    _attach_ai_generation_templates(toc, payload)

    toc_id = payload.toc_id or f"TOC-{uuid.uuid4().hex[:10].upper()}"
    from shared.toc_layouts import normalize_client_email, select_toc_layout
    client_email = normalize_client_email(payload.client_email)
    if not client_email and payload.requirement_id:
        client_email = normalize_client_email(requirement.get("client_email") or requirement.get("sender") or requirement.get("from_email"))
    # The clean, single-sheet daily plan is the default client-facing workbook.
    # The ten themed reference layouts stay available only when explicitly asked for.
    requested_layout = (payload.excel_layout or "auto").strip().lower()
    requirement_pipeline = str(requirement.get("pipeline_page") or "").strip().lower()
    requirement_target = str(requirement.get("pipeline_target") or "").strip().lower()
    requirement_batch = str(
        requirement.get("batch_flow") or requirement.get("batch_type") or requirement.get("requirement_type") or ""
    ).strip().lower()
    if requirement_pipeline == "shortlist1":
        confirmed_batch = True
    elif requirement_pipeline in {"shortlist", "linkedin-pipeline", "linkedin_pipeline"}:
        confirmed_batch = False
    else:
        confirmed_batch = not _is_proposal_requirement(requirement) and (
            "confirmed" in requirement_batch
            or (not requirement_batch and requirement_target == "shortlist1")
        )
    if requested_layout in ("", "auto"):
        toc["excel_layout"] = "confirmed_batch" if confirmed_batch else "course_workbook"
    elif requested_layout == "confirmed_batch":
        # The multi-sheet client-handoff format is reserved for confirmed batches.
        toc["excel_layout"] = "confirmed_batch" if confirmed_batch else "course_workbook"
    else:
        toc["excel_layout"] = await select_toc_layout(db, requested_layout, client_email, payload.toc_id)

    await db.toc_generations.insert_one({
        "toc_id": toc_id,
        "client_email": client_email,
        "requirement_id": payload.requirement_id,
        "trainer_id": payload.trainer_id,
        "trainer_name": payload.trainer_name,
        "trainer_email": payload.trainer_email,
        "domain": payload.domain,
        "duration_days": payload.duration_days,
        "audience_level": payload.audience_level,
        "training_dates": payload.training_dates,
        "timing": payload.timing,
        "generation_mode": toc.get("generation_mode"),
        "toc_type": payload.toc_type,
        "custom_topics": payload.custom_topics,
        "client_notes": payload.client_notes,
        "client_context": payload.client_context,
        "technology_allocations": toc.get("technology_allocations") or [],
        "toc_reuse_key": reuse_key,
        "reused_from_toc_id": toc_reused_from or None,
        "toc": toc,
        "created_at": datetime.utcnow(),
    })

    return {
        "success": True,
        "toc_id": toc_id,
        "toc_data": toc,
        "reused": toc_reused,
        "reused_from_toc_id": toc_reused_from or None,
    }


def _apply_requirement_quality(toc: dict, payload: TocRequest) -> None:
    """Do not mistake structural completeness for client scope approval."""
    warnings = list((toc.get("quality") or {}).get("review_warnings") or [])
    hours = payload.hours_per_day
    if hours is not None and not 0 < hours <= 24:
        raise HTTPException(422, "Training hours per day must be greater than zero and at most 24")
    toc["hours_per_day"] = hours
    timing = payload.timing or "To be confirmed"
    for day in toc.get("days") or []:
        day["timing"] = timing
        day["hours_per_day"] = hours
        # Dataset sessions contain fixed 9-5 times. Preserve curriculum, but
        # remove those invented times from every exported session and topic.
        for key in ("morning_session", "afternoon_session"):
            session = day.get(key) or {}
            session["time"] = "To be confirmed"
            for topic in session.get("topics") or []:
                if isinstance(topic, dict):
                    topic.pop("time", None)
            day[key] = session
    if not hours:
        warnings.append("Confirm training hours per day independently of lab-access hours")
    else:
        overloaded = []
        for index, day in enumerate(toc.get("days") or [], 1):
            # Conservative minimum planning budget: ten minutes per subtopic,
            # one practical lab (45 minutes), and a 15-minute assessment.
            minimum_minutes = len(day.get("subtopics") or []) * 10 + 60
            day["minimum_planned_minutes"] = minimum_minutes
            if minimum_minutes > hours * 60:
                overloaded.append(str(day.get("day") or index))
        if overloaded:
            warnings.append("Daily workload exceeds training hours on day(s): " + ", ".join(overloaded))

    # Search curriculum only: echoing a topic in overview/metadata is not coverage.
    curriculum = json.dumps([
        {key: day.get(key) for key in ("focus_area", "subtopics", "lab", "learning_objectives")}
        for day in toc.get("days") or []
    ], ensure_ascii=False).lower()
    requested = []
    for part in (item.strip() for item in re.split(r"[;,\n]+", payload.custom_topics or "")):
        if not part:
            continue
        detected = [
            technology for technology, patterns in _SCOPE_TECHNOLOGY_RULES
            if any(re.search(pattern, part, flags=re.IGNORECASE) for pattern in patterns)
        ]
        # A phrase such as "DevOps including AWS and Azure" describes several
        # technologies; coverage must validate each technology independently.
        # A qualified name such as "Advanced DevOps" still represents the
        # detected DevOps scope. Validate the canonical technology instead of
        # requiring that exact adjective-qualified phrase in the curriculum.
        if detected:
            requested.extend(detected)
        else:
            # Validate a combined client topic (for example, "Jenkins and
            # Monitoring") against its individual curriculum subjects.
            requested.extend(
                item.strip()
                for item in re.split(r"\s+(?:and|&)\s+", part, flags=re.IGNORECASE)
                if item.strip()
            )
    requested = list(dict.fromkeys(requested))
    from shared.toc_quality import topic_is_covered
    missing = [topic for topic in requested if not topic_is_covered(topic, curriculum)]
    if missing:
        warnings.append("Requested topics need coverage review: " + "; ".join(missing))
    quality = toc.setdefault("quality", {})
    quality["missing_requested_topics"] = missing
    quality["review_warnings"] = warnings
    scope_needs_review = not hours or (bool(overloaded) if hours else False) or bool(missing)
    if scope_needs_review and quality.get("status") != "requires_regeneration":
        quality["status"] = "requires_review"


def _as_text_list(value) -> List[str]:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if value:
        return [str(value).strip()]
    return []


def _day_subtopics(day: dict) -> List[str]:
    values = _as_text_list(day.get("subtopics"))
    for session_key in ("morning_session", "afternoon_session"):
        for item in (day.get(session_key) or {}).get("topics") or []:
            text = item.get("topic") if isinstance(item, dict) else item
            if text and str(text).strip() not in values:
                values.append(str(text).strip())
    return values


def _resource_type(text: str) -> str:
    value = str(text or "").lower()
    if any(term in value for term in ("eks", "aks", "gke", "kubernetes", "cluster")):
        return "Kubernetes / container lab"
    if any(term in value for term in ("ec2", "azure vm", "virtual machine", "linux", "jenkins", "docker")):
        return "Cloud compute / VM"
    if any(term in value for term in ("rds", "database", "sql", "postgres", "mysql")):
        return "Managed database / database lab"
    if any(term in value for term in ("s3", "blob", "storage")):
        return "Cloud storage"
    return "Software / tool lab"


def _attach_ai_generation_templates(toc: dict, payload: TocRequest) -> None:
    """Attach compact internal AI contracts used by both output generators.

    These are not client-facing workbook templates. They make the generated
    day-wise ToC the sole structured source for the ToC and lab-cost outputs.
    """
    default_timing = payload.timing or toc.get("timing") or "To be confirmed"
    hours = float(payload.hours_per_day or 0) or 0
    schedule_rows = []
    lab_rows = []
    for index, day in enumerate(toc.get("days") or [], 1):
        subtopics = _day_subtopics(day)
        tools = _as_text_list(day.get("tools"))
        practical = str(day.get("lab") or day.get("lab_task") or "Guided hands-on exercise").strip()
        outcome = "; ".join(_as_text_list(day.get("learning_objectives"))[:2]) or f"Apply {day.get('focus_area') or toc.get('domain')} in a guided lab."
        schedule_rows.append({
            "sr_no": day.get("day") or index,
            "date": day.get("date") or "To be confirmed",
            "day": f"Day {day.get('day') or index}",
            "timings": default_timing,
            "hours": hours or "To be confirmed",
            "main_topic": day.get("category") or day.get("focus_area") or day.get("title") or "Training",
            "subtopics": subtopics,
            "practical_hands_on": practical,
            "daily_outcome": outcome,
            "day_summary": "",  # deliberately trainer-owned
        })
        requirements = list(dict.fromkeys([*tools, practical]))
        for item in requirements:
            lab_rows.append({
                "day": f"Day {day.get('day') or index}",
                "main_topic": day.get("category") or day.get("focus_area") or "Training",
                "practical_hands_on": practical,
                "tool_or_service": item,
                "resource_type": _resource_type(item),
                "configuration": "To be sized from participant count and hands-on scope",
                "quantity": payload.participant_count or "To be confirmed",
                "usage_hours": hours or "To be confirmed",
                "pricing_source": "Configured provider rate card; replace with approved live pricing when available",
                "assumptions_notes": "Generated from the same AI ToC day row; verify provider region and paid licences.",
            })
    toc["ai_toc_template"] = {
        "template_name": "daily_training_schedule_v1",
        "internal_only": True,
        "fields": ["Sr No", "Date", "Day", "Timings", "Hours", "Main Topic", "Subtopics", "Practical / Hands-on", "Daily Outcome", "Day Summary"],
        "trainer_owned_fields": ["Day Summary"],
        "sunday_excluded": True,
        "rows": schedule_rows,
    }
    toc["ai_lab_cost_template"] = {
        "template_name": "lab_cost_input_v1",
        "internal_only": True,
        "inputs": {
            "technology": toc.get("domain"), "participants": payload.participant_count or "To be confirmed",
            "cloud_provider": payload.cloud_provider or "To be confirmed", "cloud_region": payload.cloud_region or "To be confirmed",
            "lab_type": payload.lab_type or "To be confirmed", "hours_per_day": hours or "To be confirmed",
        },
        "rows": lab_rows,
    }


def _minimal_toc(domain: str, days: float) -> dict:
    rounded_days = max(1, ceil(days))
    return {
        "title": f"{domain} Training",
        "subtitle": f"{rounded_days}-Day Programme",
        "domain": domain,
        "duration_days": rounded_days,
        "overview": f"A {days}-day {domain} training programme.",
        "days": [
            {
                "day": i + 1,
                "title": f"Day {i + 1}: {domain} Module {i + 1}",
                "focus_area": f"{domain} concepts and labs",
                "tools": domain,
                "morning_session": {"time": "9:00 AM - 1:00 PM", "title": "Concepts", "topics": []},
                "afternoon_session": {"time": "1:00 PM - 5:00 PM", "title": "Hands-on", "topics": []},
                "learning_objectives": [f"Understand {domain} Day {i + 1} topics"],
                "jira_practice": ["Update sprint board"],
            }
            for i in range(rounded_days)
        ],
        "tools_software": [domain],
        "certification_roadmap": [f"{domain} certification roadmap"],
    }


@router.get("/knowledge-base")
async def list_knowledge_base(db: AsyncIOMotorDatabase = Depends(get_db)):
    """List available TOC knowledge-base entries."""
    cursor = db.toc_knowledge.find({}, {"_id": 0, "domain": 1, "created_at": 1}).sort("domain", 1)
    items = [d async for d in cursor]
    return {"domains": items, "count": len(items)}
