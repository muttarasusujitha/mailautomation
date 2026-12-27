from app.project_capstone_profile import REQUIRED_GATES, RUBRIC_CATEGORIES, build_validation_report


def complete_live_results(status="passed"):
    return {
        gate["id"]: {
            "status": status,
            "evidence": [f"Observed {gate['id']} check result"],
        }
        for gate in REQUIRED_GATES
        if gate["mode"] == "live"
    }


def complete_scores():
    return {item["id"]: item["points"] for item in RUBRIC_CATEGORIES}


def complete_submission_results():
    return {
        gate["id"]: {"status": "passed", "evidence": [f"Observed {gate['id']} check result"]}
        for gate in REQUIRED_GATES if gate["mode"] == "submission"
    }


def test_missing_live_evidence_keeps_capstone_pending_and_unscored():
    report = build_validation_report(
        artifact_results=complete_submission_results(),
        score_components=complete_scores(),
    )

    assert report["status"] == "pending"
    assert report["final_score_allowed"] is False
    assert report["score"] is None


def test_pass_without_evidence_is_downgraded_to_error():
    live = complete_live_results()
    live["infrastructure"]["evidence"] = []

    report = build_validation_report(
        artifact_results=complete_submission_results(),
        live_results=live,
        score_components=complete_scores(),
    )

    infrastructure = next(gate for gate in report["gates"] if gate["id"] == "infrastructure")
    assert infrastructure["status"] == "error"
    assert report["final_score_allowed"] is False


def test_complete_evidence_and_rubric_allow_final_score():
    report = build_validation_report(
        artifact_results=complete_submission_results(),
        live_results=complete_live_results(),
        score_components=complete_scores(),
    )

    assert report["status"] == "passed"
    assert report["final_score_allowed"] is True
    assert report["score"] == 100


def test_boolean_rubric_score_does_not_count_as_numeric_score():
    scores = complete_scores()
    scores["infrastructure"] = True

    report = build_validation_report(
        artifact_results=complete_submission_results(),
        live_results=complete_live_results(),
        score_components=scores,
    )

    assert report["final_score_allowed"] is False
    assert report["score"] is None


def test_code_and_microservices_gates_are_required_submission_evidence():
    submission = complete_submission_results()
    submission.pop("code")
    report = build_validation_report(
        artifact_results=submission,
        live_results=complete_live_results(),
        score_components=complete_scores(),
    )

    code_gate = next(gate for gate in report["gates"] if gate["id"] == "code")
    microservices_gate = next(gate for gate in report["gates"] if gate["id"] == "microservices")
    assert code_gate["status"] == "pending"
    assert microservices_gate["status"] == "passed"
    assert report["final_score_allowed"] is False


def test_submitted_security_artifacts_cannot_pass_live_security_gate():
    live = complete_live_results()
    live.pop("security")
    report = build_validation_report(
        artifact_results=complete_submission_results(),
        live_results=live,
        score_components=complete_scores(),
    )

    security_artifacts = next(gate for gate in report["gates"] if gate["id"] == "security_artifacts")
    security = next(gate for gate in report["gates"] if gate["id"] == "security")
    assert security_artifacts["status"] == "passed"
    assert security["status"] == "pending"
    assert report["final_score_allowed"] is False


def test_capstone_report_lists_review_stages_in_requested_order():
    ids = [gate["id"] for gate in REQUIRED_GATES]

    assert ids.index("microservices") < ids.index("code")
    assert ids.index("code") < ids.index("infrastructure")
    assert ids.index("infrastructure") < ids.index("deployment_exposure")
    assert ids.index("deployment_exposure") < ids.index("microservices_runtime")
    assert ids.index("microservices_runtime") < ids.index("security")


def test_live_microservices_runtime_evidence_is_required():
    live = complete_live_results()
    live.pop("microservices_runtime")
    report = build_validation_report(
        artifact_results=complete_submission_results(),
        live_results=live,
        score_components=complete_scores(),
    )

    runtime_gate = next(gate for gate in report["gates"] if gate["id"] == "microservices_runtime")
    assert runtime_gate["status"] == "pending"
    assert report["final_score_allowed"] is False
