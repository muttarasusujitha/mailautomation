from typing import Any, Dict


def _clean(value: Any) -> str:
    return str(value or "").strip()


def _client_requirement_text(requirement: Dict[str, Any]) -> str:
    metadata = requirement.get("metadata") or {}
    return _clean(
        requirement.get("requirement_source_text")
        or metadata.get("requirement_source_text")
        or requirement.get("client_requirement_text")
        or metadata.get("original_body")
        or requirement.get("original_body")
        or requirement.get("requirement_text")
        or requirement.get("description")
    )


def _has_explicit_proposal_intent(requirement: Dict[str, Any]) -> bool:
    metadata = requirement.get("metadata") if isinstance(requirement.get("metadata"), dict) else {}
    intent = " ".join(_clean(value) for value in (
        requirement.get("client_requirement_text"), requirement.get("client_request"),
        requirement.get("original_body"), requirement.get("subject"),
        metadata.get("original_body"), metadata.get("original_subject"),
    )).lower()
    if any(signal in intent for signal in (
        "confirmed training", "training confirmed", "program confirmation",
        "purchase order", "purchase order no", "po no", "po number",
    )):
        return False
    return any(signal in intent for signal in (
        "proposal", "trainer options", "suitable trainer", "share profiles",
        "trainer profile", "trainer profiles", "quotation", "quote",
    ))


def is_proposal_requirement(requirement: Dict[str, Any]) -> bool:
    page = _clean(requirement.get("pipeline_page")).lower().strip("/")
    if page in {"shortlist", "shortlist1"}:
        return page == "shortlist"
    if page in {"linkedin-pipeline", "linkedin_pipeline"}:
        return False
    if _has_explicit_proposal_intent(requirement):
        return True
    flow_value = _clean(
        requirement.get("batch_flow")
        or requirement.get("batch_type")
        or requirement.get("requirement_type")
    ).lower()
    if "proposal" in flow_value:
        return True
    if "confirmed" in flow_value:
        return False
    target = _clean(requirement.get("pipeline_target")).lower().strip("/")
    if target in {"shortlist", "shortlist1"}:
        return target == "shortlist"
    request_text = _client_requirement_text(requirement).lower()
    return any(marker in request_text for marker in (
        "mode: to be confirmed",
        "duration: to be confirmed",
        "location: to be confirmed",
        "upcoming corporate training",
        "immediate requirement",
    ))
