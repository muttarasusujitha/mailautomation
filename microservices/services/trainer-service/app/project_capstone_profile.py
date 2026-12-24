"""Reusable validation contract for infrastructure and application capstones.

The Smart Hospital case study is one possible assignment, not a baked-in
grading template. Per-assignment coding checks provide the task-specific
acceptance tests; these gates cover evidence that must come from the deployed
project and its operations.
"""

PROFILE_ID = "project-capstone-v1"


def namespace_for(course_id, learner_id):
    """Stable, isolated namespace name for one learner inside one course."""
    import hashlib
    digest = hashlib.sha256(f"{course_id}:{learner_id}".encode("utf-8")).hexdigest()[:20]
    return "tscap-" + digest

REQUIRED_GATES = (
    {"id": "microservices", "label": "Microservice boundaries, dependencies and health checks", "mode": "submission"},
    {"id": "code", "label": "Instructor-authored code tests in the isolated runner", "mode": "submission"},
    {"id": "artifacts", "label": "Source, configuration and deployment artifacts", "mode": "submission"},
    {"id": "infrastructure", "label": "Deployed infrastructure, network and firewall rules", "mode": "live"},
    {"id": "deployment_exposure", "label": "Instructor-specified HTTPS port and deployed application response", "mode": "live"},
    {"id": "microservices_runtime", "label": "Live microservice readiness, endpoints and dependency response", "mode": "live"},
    {"id": "cloud_cost", "label": "Observed cloud spend against the approved budget", "mode": "live"},
    {"id": "kubernetes_workloads", "label": "Kubernetes deployment, service, job and ingress status", "mode": "live"},
    {"id": "application", "label": "Application URL, health and required behavior", "mode": "live"},
    {"id": "acceptance_scenarios", "label": "Assignment-specific acceptance scenarios and outputs", "mode": "live"},
    {"id": "security_artifacts", "label": "Submitted security configuration and dependency evidence", "mode": "submission"},
    {"id": "security", "label": "Identity, permissions, secrets and data boundaries", "mode": "live"},
    {"id": "observability_artifacts", "label": "Submitted metrics, dashboard and alert configuration", "mode": "submission"},
    {"id": "observability", "label": "Logs, metrics, traces and alert evidence", "mode": "live"},
    {"id": "reliability", "label": "Failure handling, recovery and stated service objectives", "mode": "live"},
    {"id": "reproducibility", "label": "Clean deployment and documented handoff", "mode": "live"},
)

# Default 100-point capstone rubric. The assignment's deterministic checks are
# still authored for its own requirements; these categories structure review.
RUBRIC_CATEGORIES = (
    {"id": "infrastructure", "label": "Infrastructure and network design", "points": 20},
    {"id": "application", "label": "Application behavior and outputs", "points": 25},
    {"id": "integration", "label": "Architecture and service integration", "points": 15},
    {"id": "security", "label": "Security, access and data handling", "points": 15},
    {"id": "observability", "label": "Monitoring and operational evidence", "points": 10},
    {"id": "reliability", "label": "Testing, recovery and reliability", "points": 10},
    {"id": "handoff", "label": "Documentation and reproducibility", "points": 5},
)


def build_validation_report(artifact_results=None, live_results=None, score_components=None):
    """Return a fail-closed report; missing live evidence never counts as a pass."""
    artifact_results = artifact_results or {}
    live_results = live_results or {}
    score_components = score_components or {}
    gates = []
    for gate in REQUIRED_GATES:
        source = artifact_results if gate["mode"] == "submission" else live_results
        result = source.get(gate["id"], {})
        status = result.get("status", "pending") if isinstance(result, dict) else "error"
        if status not in {"passed", "failed", "pending", "error", "not_applicable"}:
            status = "error"
        evidence = result.get("evidence", []) if isinstance(result, dict) else []
        if not isinstance(evidence, list):
            evidence = []
        evidence = [str(item).strip()[:500] for item in evidence if str(item).strip()][:20]
        # A gate cannot pass from a status flag alone. Every pass and
        # not-applicable result must carry a concrete observation/reason.
        if status in {"passed", "not_applicable"} and not evidence:
            status = "error"
        gates.append({**gate, "status": status, "evidence": evidence})

    statuses = [gate["status"] for gate in gates]
    final_status = "passed" if statuses and all(status in {"passed", "not_applicable"} for status in statuses) else (
        "failed" if "failed" in statuses else "error" if "error" in statuses else "pending")

    rubric = []
    for item in RUBRIC_CATEGORIES:
        raw_awarded = score_components.get(item["id"])
        try:
            if isinstance(raw_awarded, bool):
                raise ValueError("boolean is not a rubric score")
            awarded = float(raw_awarded) if raw_awarded is not None else None
        except (TypeError, ValueError):
            awarded = None
        if awarded is not None and (awarded != awarded or awarded < 0 or awarded > item["points"]):
            awarded = None
        rubric.append({**item, "awarded": awarded, "status": "scored" if awarded is not None else "pending"})

    score_complete = all(row["awarded"] is not None for row in rubric)
    final_score_allowed = final_status == "passed" and score_complete
    return {
        "profile_id": PROFILE_ID,
        "status": final_status,
        "final_score_allowed": final_score_allowed,
        "gates": gates,
        "rubric": rubric,
        "max_score": sum(item["points"] for item in RUBRIC_CATEGORIES),
        "score": sum(row["awarded"] for row in rubric) if final_score_allowed else None,
        "data_policy": "Use only instructor-approved test data; never submit live credentials or regulated personal data.",
    }
