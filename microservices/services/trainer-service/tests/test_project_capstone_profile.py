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


def test_missing_live_evidence_keeps_capstone_pending_and_unscored():
    report = build_validation_report(
        artifact_results={"artifacts": {"status": "passed", "evidence": ["test-1 passed"]}},
        score_components=complete_scores(),
    )

    assert report["status"] == "pending"
    assert report["final_score_allowed"] is False
    assert report["score"] is None


def test_pass_without_evidence_is_downgraded_to_error():
    live = complete_live_results()
    live["infrastructure"]["evidence"] = []

    report = build_validation_report(
        artifact_results={"artifacts": {"status": "passed", "evidence": ["test-1 passed"]}},
        live_results=live,
        score_components=complete_scores(),
    )

    infrastructure = next(gate for gate in report["gates"] if gate["id"] == "infrastructure")
    assert infrastructure["status"] == "error"
    assert report["final_score_allowed"] is False


def test_complete_evidence_and_rubric_allow_final_score():
    report = build_validation_report(
        artifact_results={"artifacts": {"status": "passed", "evidence": ["test-1 passed"]}},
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
        artifact_results={"artifacts": {"status": "passed", "evidence": ["test-1 passed"]}},
        live_results=complete_live_results(),
        score_components=scores,
    )

    assert report["final_score_allowed"] is False
    assert report["score"] is None
