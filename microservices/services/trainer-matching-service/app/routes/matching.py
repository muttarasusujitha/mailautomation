"""Trainer matching against a requirement."""
import hmac
import re
import math
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from app.config import get_settings
from shared.trainer_targets import TRAINER_RESULT_TARGET

router = APIRouter()

STOP_WORDS = {"and", "or", "the", "a", "an", "in", "with", "for", "to", "of", "on", "at", "by"}


@router.post("/shortlist/{requirement_id}/refresh")
async def refresh_and_store_shortlist(
    requirement_id: str,
    requirement: Dict[str, Any],
    x_internal_service_token: str | None = Header(default=None, alias="X-Internal-Service-Token"),
):
    """Score a requirement and ask trainer-service to persist its owned shortlist."""
    settings = get_settings()
    if (not settings.INTERNAL_SERVICE_TOKEN or not x_internal_service_token
            or not hmac.compare_digest(settings.INTERNAL_SERVICE_TOKEN, x_internal_service_token)):
        raise HTTPException(401, "Valid internal service token required")
    if str(requirement.get("requirement_id") or "") != requirement_id:
        raise HTTPException(422, "Requirement id does not match the request path")

    raw_skills = requirement.get("required_skills") or requirement.get("skills") or []
    if isinstance(raw_skills, str):
        raw_skills = [item for item in re.split(r"[,\s]+", raw_skills) if item and item.lower() not in STOP_WORDS]
    try:
        experience = max(0.0, float(requirement.get("min_experience_years") or 0))
    except (TypeError, ValueError):
        experience = 0.0
    match = await match_trainers(MatchRequest(
        skills=[str(item) for item in raw_skills if str(item).strip()],
        domain=str(requirement.get("technology_needed") or requirement.get("domain") or ""),
        location=str(requirement.get("preferred_location") or requirement.get("location") or ""),
        min_experience_years=experience,
        required_certifications=requirement.get("required_certifications") or [],
        preferred_certifications=requirement.get("preferred_certifications") or [],
        certification_required=bool(requirement.get("certification_required")),
        budget_total=requirement.get("budget_total") or requirement.get("client_budget") or requirement.get("training_commercial_amount"),
    ))

    now = datetime.utcnow()
    top_trainers = []
    for rank, trainer in enumerate(match.get("trainers") or [], start=1):
        candidate = dict(trainer)
        candidate["match_score"] = candidate.pop("_match_score", 0)
        candidate["rank"] = rank
        candidate.setdefault("pipeline_status", "shortlisted")
        top_trainers.append(candidate)
    total_evaluated = int(match.get("total_evaluated") or 0)
    shortlist = {
        "requirement_id": requirement_id,
        "company_id": requirement.get("company_id", ""),
        "client_company": requirement.get("client_company", ""),
        "client_contact_name": requirement.get("client_contact_name") or requirement.get("client_name", ""),
        "client_contact_email": requirement.get("client_contact_email") or requirement.get("client_email", ""),
        "technology_needed": requirement.get("technology_needed") or requirement.get("domain", ""),
        "batch_flow": requirement.get("batch_flow", ""),
        "batch_type": requirement.get("batch_type", ""),
        "requirement_type": requirement.get("requirement_type", ""),
        "pipeline_target": requirement.get("pipeline_target", ""),
        "pipeline_page": requirement.get("pipeline_page", ""),
        "top_trainers": top_trainers,
        "total_matched": int(match.get("total_matched") or len(top_trainers)),
        "total_trainers_scanned": total_evaluated,
        "total_available": total_evaluated,
        "category_filter_applied": False,
        "no_category_match": bool(requirement.get("technology_needed") or requirement.get("domain")) and not top_trainers,
        "category_match_count": int(match.get("total_matched") or len(top_trainers)),
        "pipeline_summary": {
            "pipeline_version": "trainer-match-microservice-v2",
            "status": "completed",
            "total_candidates": total_evaluated,
            "ranked_count": len(top_trainers),
            "top_count": len(top_trainers),
            "warnings": [],
            "errors": [],
        },
        "pipeline_stage_log": [{
            "stage": "microservice_matching", "status": "completed",
            "detail": {"total_trainers_scanned": total_evaluated, "ranked_count": len(top_trainers)},
            "at": now.isoformat(),
        }],
        "matching_pipeline_version": "trainer-match-microservice-v2",
        "pipeline_warnings": [],
        "pipeline_errors": [],
        "auto_created": True,
        "updated_at": now,
    }
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.put(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/matching-result/{requirement_id}",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                json={"shortlist": shortlist},
            )
            response.raise_for_status()
            saved = response.json().get("shortlist") or shortlist
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Trainer service could not persist the matching result") from exc
    return {
        "requirement_id": requirement_id,
        "total_matched": int(match.get("total_matched") or len(top_trainers)),
        "total_trainers_scanned": total_evaluated,
        "total_available": total_evaluated,
        "top_trainers": len(top_trainers),
        "top_trainers_list": saved.get("top_trainers") or top_trainers,
        "pipeline_summary": saved.get("pipeline_summary") or shortlist["pipeline_summary"],
        "shortlist": saved,
    }


def _score_trainer(
    trainer: Dict[str, Any], skills: List[str], domain: str, location: str,
    min_experience_years: float = 0,
    required_certifications: Optional[List[str]] = None,
    preferred_certifications: Optional[List[str]] = None,
    certification_required: bool = False,
) -> float:
    from shared.toc_quality import topic_is_covered
    score = 0.0
    t_text = " ".join([
        str(trainer.get("technology_category") or ""),
        " ".join(trainer.get("skills") or []),
        " ".join(trainer.get("secondary_categories") or []),
        str(trainer.get("summary") or ""),
        str(trainer.get("technologies") or ""),
    ]).lower()

    matched_skills = [skill for skill in skills if topic_is_covered(skill, t_text)]
    domain_match = bool(domain and topic_is_covered(domain, t_text))
    if (skills and len(matched_skills) != len(skills)) or (not skills and not domain_match):
        return 0.0
    if domain and not domain_match:
        return 0.0
    from shared.trainer_experience import profile_experience_years
    experience = profile_experience_years(trainer) or 0.0
    if experience < min_experience_years:
        return 0.0
    from shared.trainer_certifications import certification_matches, trainer_certification_evidence
    certification_evidence = trainer_certification_evidence(trainer)
    required_certifications = required_certifications or []
    if any(not certification_matches(cert, certification_evidence) for cert in required_certifications):
        return 0.0
    if certification_required and not certification_evidence:
        return 0.0
    for skill in matched_skills:
        if skill:
            score += 10.0

    if domain_match:
        score += 15.0

    def number(value, maximum):
        try:
            value = float(value or 0)
            return max(0, min(maximum, value)) if math.isfinite(value) else 0
        except (TypeError, ValueError):
            return 0
    score += min(experience * 1.5, 15.0)
    score += min(4.0, 2.0 * sum(
        certification_matches(cert, certification_evidence) for cert in (preferred_certifications or [])
    ))

    if location:
        from shared.trainer_location import locations_match
        candidate_location = trainer.get("location") or trainer.get("current_location") or trainer.get("base_location")
        if not locations_match(location, candidate_location):
            return 0.0
        score += 5.0

    rank = number(trainer.get("resume_rank_score"), 100)
    score += rank * 0.2

    return round(min(score, 100), 2)


class MatchRequest(BaseModel):
    requirement_id: Optional[str] = None
    skills: List[str] = []
    domain: Optional[str] = ""
    location: Optional[str] = ""
    min_experience_years: Optional[float] = Field(None, ge=0)
    required_certifications: List[str] = []
    preferred_certifications: List[str] = []
    certification_required: bool = False
    # `budget` remains a backwards-compatible per-day ceiling. New callers
    # should say explicitly whether their ceiling is daily or for the course.
    budget: Optional[float] = Field(None, ge=0)
    budget_per_day: Optional[float] = Field(None, ge=0)
    budget_total: Optional[float] = Field(None, ge=0)
    top_n: int = TRAINER_RESULT_TARGET


def _budget_per_day(payload: MatchRequest, requirement: Dict[str, Any]) -> tuple[Optional[float], str]:
    """Resolve a comparable daily trainer-rate ceiling without guessing units."""
    def amount(value: Any) -> Optional[float]:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) and number >= 0 else None

    from shared.requirement_duration import training_duration
    requirement_days = training_duration(requirement).get("duration_days")

    if payload.budget_per_day is not None:
        return payload.budget_per_day, "request_per_day"
    if payload.budget_total is not None:
        total = payload.budget_total
        days = float(requirement_days or 0)
        if not math.isfinite(days):
            days = 0
        return (total / days, "request_total") if days > 0 else (None, "total_missing_duration")
    if payload.budget is not None:
        return payload.budget, "legacy_request_per_day"

    per_day = next((requirement.get(key) for key in ("budget_per_day", "client_budget_per_day")
                    if requirement.get(key) is not None), None)
    if per_day is not None:
        parsed = amount(per_day)
        if parsed is None:
            return None, "invalid_budget"
        return parsed, "requirement_per_day"

    total = next((requirement.get(key) for key in
                  ("budget_total", "client_budget", "approved_client_budget", "budget")
                  if requirement.get(key) is not None), None)
    if total is None:
        return None, "not_provided"
    parsed_total = amount(total)
    if parsed_total is None:
        return None, "invalid_budget"
    days = float(requirement_days or 0)
    if not math.isfinite(days):
        days = 0
    return (parsed_total / days, "requirement_total") if days > 0 else (None, "total_missing_duration")


@router.post("/match")
async def match_trainers(
    payload: MatchRequest,
):
    """Score and rank trainers against a requirement."""
    req: Dict[str, Any] = {}
    if payload.requirement_id:
        settings = get_settings()
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.get(
                    f"{settings.CLIENT_REQUIREMENTS_SERVICE_URL.rstrip('/')}/api/v1/requirements/internal/by-id/{payload.requirement_id}",
                    headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
                )
                response.raise_for_status()
                req = response.json().get("requirement") or {}
        except httpx.HTTPError as exc:
            raise HTTPException(502, "Requirement service unavailable for matching") from exc

    skills = payload.skills or [s for s in re.split(r"[,\s]+", str(req.get("skills") or "")) if s and s not in STOP_WORDS]
    domain = payload.domain or str(req.get("technology_needed") or req.get("domain") or "")
    location = payload.location or str(req.get("location") or "")
    min_experience_years = payload.min_experience_years
    if min_experience_years is None:
        try:
            min_experience_years = max(0.0, float(req.get("min_experience_years") or 0))
        except (TypeError, ValueError):
            min_experience_years = 0.0
    budget_limit, budget_basis = _budget_per_day(payload, req)
    required_certifications = payload.required_certifications or req.get("required_certifications") or []
    preferred_certifications = payload.preferred_certifications or req.get("preferred_certifications") or []
    certification_required = bool(payload.certification_required or req.get("certification_required"))
    budget_basis_unresolved = budget_basis in {"total_missing_duration", "invalid_budget"}

    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/trainers/internal/matching-candidates",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
            response.raise_for_status()
            trainers = response.json().get("trainers") or []
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Trainer service unavailable for matching") from exc

    scored = []
    unpriced = []
    for t in trainers:
        s = _score_trainer(
            t, skills, domain, location, min_experience_years,
            required_certifications, preferred_certifications, certification_required,
        )
        if s > 0:
            try:
                day_rate = float(t.get("day_rate")) if t.get("day_rate") is not None else None
            except (TypeError, ValueError):
                day_rate = None
            if day_rate is not None and (not math.isfinite(day_rate) or day_rate < 0):
                day_rate = None
            if budget_limit is not None and day_rate is not None and day_rate > budget_limit:
                continue
            if budget_basis_unresolved or (budget_limit is not None and day_rate is None):
                unpriced.append({**t, "_match_score": s, "budget_status": "unknown"})
                continue
            budget_status = (
                "not_checked" if budget_limit is None else
                "unknown" if day_rate is None else "within_budget"
            )
            scored.append({**t, "_match_score": s, "budget_status": budget_status})

    scored.sort(key=lambda x: (x["budget_status"] == "unknown", -x["_match_score"]))
    # This endpoint is also used by ad-hoc matching screens; enforce the
    # system policy here instead of relying on each caller's payload.
    top = scored[:max(1, min(payload.top_n, TRAINER_RESULT_TARGET))]

    return {
        "matched": len(top),
        "total_matched": len(scored),
        "total_evaluated": len(trainers),
        "budget_per_day_limit": budget_limit,
        "budget_basis": budget_basis,
        "unpriced_candidates": unpriced,
        "requirement_id": payload.requirement_id,
        "trainers": top,
    }


@router.get("/shortlist/{requirement_id}")
async def get_shortlist(requirement_id: str):
    """Return trainers already shortlisted for a requirement."""
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                f"{settings.TRAINER_SERVICE_URL.rstrip('/')}/api/v1/shortlists/internal/by-requirement/{requirement_id}",
                headers={"X-Internal-Service-Token": settings.INTERNAL_SERVICE_TOKEN},
            )
            response.raise_for_status()
            shortlist = response.json().get("shortlist") or {}
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Shortlist service unavailable") from exc
    items = [shortlist] if shortlist else []
    return {"requirement_id": requirement_id, "shortlisted": items, "count": len(items)}
