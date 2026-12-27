import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from app.routes import agent_orchestrator
from app.routes.agent_orchestrator import _client_decision, agent_summary
from app.routes.agent_orchestrator import (
    AgentDecisionCreate, _matching_decision, _outreach_decision, _exception_decision,
    _execute_agent_action, _log_decision, _requires_human,
)
from pymongo.errors import DuplicateKeyError


def client_email(**overrides):
    return {
        "email_id": "test-client",
        "extracted": {"technology_needed": "Python", "duration_days": 5, "budget_total": 10000},
        **overrides,
    }


@pytest.mark.parametrize("score", [0, 0.2, 0.69])
def test_low_confidence_is_recorded_without_human_review_gate(score):
    decision = _client_decision(client_email(auto_send_confidence=score, confidence=0.95))
    assert decision.confidence == score
    assert not decision.requires_human


@pytest.mark.parametrize("score", ["invalid", "NaN", float("inf"), -1, 2, {}])
def test_invalid_confidence_is_recorded_without_review_instead_of_crashing(score):
    decision = _client_decision(client_email(confidence=score))
    assert decision.confidence == 0
    assert not decision.requires_human


def test_missing_confidence_uses_uncertain_default():
    decision = _client_decision(client_email())
    assert decision.confidence == 0.65
    assert not decision.requires_human


@pytest.mark.parametrize("action", ["payment", "make_payment", "refund", "payout", "transfer_funds"])
def test_payment_actions_are_the_only_human_approval_gate(action):
    assert _requires_human(action, confidence=0.1)


@pytest.mark.parametrize("action", ["recommend", "send_reminder", "send_email", "book_interview"])
def test_nonpayment_actions_do_not_require_human_approval_even_when_flagged(action):
    assert not _requires_human(action, confidence=0.0, explicit=True)


def test_valid_confidence_and_malformed_extraction():
    assert _client_decision(client_email(confidence="0.9")).confidence == 0.9
    decision = _client_decision(client_email(extracted="bad data"))
    assert decision.metadata["missing_fields"] == ["technology", "duration", "budget"]


def test_matching_ranks_eligible_trainers_and_excludes_rejections():
    decision = _matching_decision({"requirement_id": "R1"}, {"top_trainers": [
        {"trainer_id": "A", "match_score": 70},
        {"trainer_id": "B", "match_score": 95, "pipeline_status": "rejected"},
        {"trainer_id": "C", "match_score": 90},
        {"trainer_id": "D", "match_score": "NaN"},
    ]})
    assert [row["trainer_id"] for row in decision.metadata["ranked_trainers"]] == ["C", "A", "D"]
    assert decision.confidence == 0.9


def test_missing_matches_are_recorded_without_human_review():
    decision = _matching_decision({"requirement_id": "R1"}, {})
    assert not decision.requires_human
    assert decision.metadata["ranked_trainers"] == []


def test_outreach_and_exception_never_create_a_nonpayment_review_gate():
    decision = _outreach_decision(client_email(extracted={}))
    assert decision.action == "prepare_contextual_outreach"
    assert not _requires_human(decision.action, decision.confidence, decision.requires_human)
    assert "clarification" in decision.decision
    exception = _exception_decision(decision)
    assert exception is None
    assert _exception_decision(_client_decision(client_email(confidence=0.9))) is None


def test_concurrent_identical_decisions_are_saved_once_and_changes_are_retained():
    class Collection:
        def __init__(self):
            self.docs = {}

        async def insert_one(self, doc):
            await asyncio.sleep(0)
            if doc["_id"] in self.docs:
                raise DuplicateKeyError("duplicate")
            self.docs[doc["_id"]] = dict(doc)

    async def run():
        collection = Collection()
        db = {"agent_decisions": collection}
        candidate = _client_decision(client_email(confidence=0.9))
        results = await asyncio.gather(*[_log_decision(db, candidate, True) for _ in range(20)])
        assert sum(result is not None for result in results) == 1
        assert len(collection.docs) == 1
        candidate.confidence = 0.2
        changed = await _log_decision(db, candidate, True)
        assert not changed["requires_human"]
        assert len(collection.docs) == 2
    asyncio.run(run())


def test_executable_decision_has_durable_runtime_state_separate_from_its_result():
    class Collection:
        async def insert_one(self, doc):
            self.doc = dict(doc)

    async def run():
        collection = Collection()
        candidate = agent_orchestrator._toc_quality_decision({
            "toc_id": "TOC-1", "duration_days": 1,
            "toc": {"days": [{"day": 1, "subtopics": ["One", "Two"]}]},
        })
        saved = await _log_decision({"agent_decisions": collection}, candidate)
        assert saved["status"] == "planned"
        assert saved["decision_status"] == "quality_checked"
    asyncio.run(run())


def test_orchestration_id_is_saved_as_trace_metadata_without_changing_deduplication():
    class Collection:
        def __init__(self):
            self.docs = {}

        async def insert_one(self, doc):
            if doc["_id"] in self.docs:
                raise DuplicateKeyError("duplicate")
            self.docs[doc["_id"]] = dict(doc)

        async def find_one(self, query, projection=None):
            doc = dict(self.docs[query["_id"]])
            if projection and projection.get("_id") == 0:
                doc.pop("_id", None)
            return doc

    async def run():
        collection = Collection()
        db = {"agent_decisions": collection}
        candidate = _client_decision(client_email(confidence=0.9))

        first = await _log_decision(db, candidate, deduplicate=True, orchestration_id="ORC-1234567890AB")
        duplicate = await _log_decision(db, candidate, deduplicate=True, orchestration_id="ORC-ABCDEF123456")

        assert first["orchestration_id"] == "ORC-1234567890AB"
        assert duplicate is None
        assert len(collection.docs) == 1

    asyncio.run(run())


@pytest.mark.parametrize("rows,total,review", [([], 0, 0), ([
    {"_id": "client_requirement_agent", "count": 7, "review": 3},
    {"_id": "commercial_agent", "count": 4, "review": 1},
], 11, 4)])
def test_summary_totals_match_role_counts_without_extra_count_queries(rows, total, review):
    class Collection:
        async def aggregate(self, pipeline):
            for row in rows:
                yield row

        def find(self, *args):
            return self

        def sort(self, *args):
            return self

        def limit(self, *args):
            return self

        async def to_list(self, *args):
            return []

    result = asyncio.run(agent_summary({"agent_decisions": Collection()}))
    assert result["total"] == total
    assert result["requires_human"] == review


def test_client_agent_accepts_duration_text():
    decision = _client_decision(client_email(extracted={
        "technology_needed": "DevOps", "duration_text": "20 Training Days", "budget_total": 10000,
    }, confidence=0.9))
    assert decision.metadata["missing_fields"] == []
    assert "Proceed" in decision.decision


def test_template_mode_does_not_call_the_agent_llm(monkeypatch):
    called = {}

    async def wording(decisions):
        called["yes"] = True
        return {}

    monkeypatch.setattr(agent_orchestrator, "_fetch_agentic_wording", wording)
    db = {"automation_settings": SimpleNamespace(find_one=AsyncMock(return_value={"value": "template"}))}
    decisions = [{"agent_role": "client_requirement_agent", "entity_id": "E1", "metadata": {}}]
    asyncio.run(agent_orchestrator._attach_agentic_wording(db, decisions, True))
    assert "yes" not in called
    assert "llm" not in decisions[0]["metadata"]


def test_ai_mode_stores_client_shortlist_and_toc_notes(monkeypatch):
    monkeypatch.setattr(agent_orchestrator, "_requirements_service_request", AsyncMock(return_value={"generation_mode": "ai"}))
    async def wording(decisions):
        return {("client_requirement_agent", "E1"): {
            "client_text": "Please confirm the Python dates.",
            "shortlist_note": "Two trainers match the Python scope.",
            "toc_note": "Draft a Python TOC from the known scope.",
            "provider": "llm",
        }}

    monkeypatch.setattr(agent_orchestrator, "_fetch_agentic_wording", wording)
    updates = []

    class Decisions:
        async def update_one(self, query, update):
            updates.append((query, update))

        def find(self, *args, **kwargs):
            return self

        def sort(self, *args, **kwargs):
            return self

        def limit(self, *args, **kwargs):
            return self

        async def to_list(self, *args, **kwargs):
            return []

    db = {
        "automation_settings": SimpleNamespace(find_one=AsyncMock(return_value={"value": "ai"})),
        "agent_decisions": Decisions(),
    }
    decisions = [{
        "agent_role": "client_requirement_agent",
        "entity_id": "E1",
        "decision_id": "AGD-1",
        "metadata": {},
    }]
    asyncio.run(agent_orchestrator._attach_agentic_wording(db, decisions, False))
    note = decisions[0]["metadata"]["llm"]
    assert note["client_text"] == "Please confirm the Python dates."
    assert note["shortlist_note"].startswith("Two trainers")
    assert "TOC" in note["toc_note"]
    assert updates[0][0] == {"decision_id": "AGD-1"}


def test_ai_mode_includes_every_application_agent(monkeypatch):
    monkeypatch.setattr(agent_orchestrator, "_requirements_service_request", AsyncMock(return_value={"generation_mode": "ai"}))
    seen = {}

    async def wording(decisions):
        seen["roles"] = [item["agent_role"] for item in decisions]
        return {}

    monkeypatch.setattr(agent_orchestrator, "_fetch_agentic_wording", wording)

    class Decisions:
        def find(self, *args, **kwargs):
            return self

        def sort(self, *args, **kwargs):
            return self

        def limit(self, *args, **kwargs):
            return self

        async def to_list(self, *args, **kwargs):
            return []

    db = {
        "automation_settings": SimpleNamespace(find_one=AsyncMock(return_value={"value": "ai"})),
        "agent_decisions": Decisions(),
    }
    decisions = [
        {"agent_role": role, "entity_id": role, "metadata": {}}
        for role in agent_orchestrator.AGENT_ROLES
    ]
    asyncio.run(agent_orchestrator._attach_agentic_wording(db, decisions, True))
    assert set(seen["roles"]) == set(agent_orchestrator.AGENT_ROLES)


def test_tool_registry_only_advertises_executable_domain_tools():
    result = asyncio.run(agent_orchestrator.list_agent_tools())
    tools = {item["agent_role"]: {tool["name"] for tool in item["tools"]} for item in result["tools"]}
    assert set(tools) == set(agent_orchestrator.AGENT_ROLES)
    assert "refresh_trainer_matches" in tools["trainer_matching_agent"]
    assert "calculate_commercial_summary" in tools["commercial_agent"]
    assert "persist_requirement_findings" in tools["client_requirement_agent"]
    assert "prepare_contextual_outreach" in tools["outreach_agent"]
    assert "persist_toc_quality_audit" in tools["curriculum_toc_agent"]
    assert "materialize_resume_evidence" in tools["resume_evidence_agent"]
    assert "activate_valid_trainer_profile" in tools["resume_evidence_agent"]
    assert "persist_travel_options" in tools["travel_logistics_agent"]
    assert result["payment_approval_actions"] == sorted(agent_orchestrator.PAYMENT_APPROVAL_ACTIONS)


def test_agents_can_be_selected_and_run_independently():
    requirement = _client_decision(client_email(extracted={}))
    match = _matching_decision({"requirement_id": "REQ-1"}, {})
    selected = agent_orchestrator._select_agent_candidates(
        [requirement, match], "client_requirement_agent",
    )
    assert [item.agent_role for item in selected] == ["client_requirement_agent"]
    assert len(agent_orchestrator._select_agent_candidates([requirement, match], None)) == 2
    with pytest.raises(HTTPException) as exc:
        agent_orchestrator._select_agent_candidates([requirement], "unknown_agent")
    assert exc.value.status_code == 404


def test_dry_run_previews_tool_without_database_mutations():
    class ForbiddenDb:
        def __getitem__(self, name):
            raise AssertionError(f"dry run touched {name}")

    decision = AgentDecisionCreate(
        agent_role="curriculum_toc_agent", entity_type="toc_generation", entity_id="TOC-1",
        decision="Persist ToC audit", action="record_toc_quality", confidence=0.95,
    )
    result = asyncio.run(_execute_agent_action(ForbiddenDb(), decision, {"decision_id": "AGD-1"}, dry_run=True))
    assert result == {"success": True, "dry_run": True, "status": "would_execute", "tool": "persist_toc_quality_audit"}


def test_payment_action_stops_at_payment_approval_without_touching_a_tool():
    class ForbiddenDb:
        def __getitem__(self, name):
            raise AssertionError(f"payment tool must not access {name}")

    decision = AgentDecisionCreate(
        agent_role="payment_control_agent", entity_type="payment", entity_id="PAY-1",
        decision="Wait for finance approval", action="payment", confidence=0.99,
    )
    result = asyncio.run(_execute_agent_action(ForbiddenDb(), decision, {"decision_id": "AGD-2"}))
    assert result["approval_required"] is True
    assert result["status"] == "pending_payment_approval"


def test_role_cannot_execute_another_agents_tool():
    class ForbiddenDb:
        def __getitem__(self, name):
            raise AssertionError(f"unapproved tool accessed {name}")

    decision = AgentDecisionCreate(
        agent_role="client_requirement_agent", entity_type="resume_upload", entity_id="UP-1",
        decision="Profile resume", action="profile_evidence_ready", confidence=0.95,
    )
    result = asyncio.run(_execute_agent_action(ForbiddenDb(), decision, {"decision_id": "AGD-3"}))
    assert result["success"] is False
    assert result["status"] == "role_tool_not_allowlisted"


def test_exception_agent_creates_automatic_retry_plan_for_failed_tools():
    decision = agent_orchestrator._exception_decision({
        "decision_id": "AGD-FAILED", "agent_role": "curriculum_toc_agent",
        "entity_type": "toc_generation", "entity_id": "TOC-1", "status": "execution_failed",
        "action_execution": {"tool": "persist_toc_quality_audit", "status": "source_not_found"},
    })
    assert decision.agent_role == "exception_review_agent"
    assert decision.action == "record_retryable_failure"
    assert decision.metadata["source_decision_id"] == "AGD-FAILED"
    assert not _requires_human(decision.action, decision.confidence, decision.requires_human)


def test_matching_agent_executes_refresh_tool_and_persists_result(monkeypatch):
    class Decisions:
        def __init__(self):
            self.updates = []

        async def update_one(self, query, update):
            self.updates.append((query, update))
            return SimpleNamespace(modified_count=1)

    class Requirements:
        async def find_one(self, query, projection=None):
            return {"requirement_id": query["requirement_id"], "technology_needed": "DevOps"}

    async def refresh(db, requirement):
        return {"top_trainers": [{"trainer_id": "TR-1"}], "total_matched": 4}

    monkeypatch.setattr(agent_orchestrator, "_requirements_service_request", AsyncMock(return_value={"requirement": {"requirement_id": "REQ-1", "technology_needed": "DevOps"}}))
    monkeypatch.setattr(agent_orchestrator, "settings", SimpleNamespace(
        INTERNAL_SERVICE_TOKEN="test-token", TRAINER_MATCHING_SERVICE_URL="http://matching.test", AGENT_ROLE="",
    ))

    class MatchingClient:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, *args, **kwargs):
            import httpx
            return httpx.Response(200, json={"top_trainers": [{"trainer_id": "TR-1"}], "total_matched": 4}, request=httpx.Request("POST", "http://matching.test"))

    monkeypatch.setattr(agent_orchestrator.httpx, "AsyncClient", lambda *args, **kwargs: MatchingClient())
    db = {"agent_decisions": Decisions()}
    candidate = AgentDecisionCreate(
        agent_role="trainer_matching_agent", entity_type="requirement", entity_id="REQ-1",
        decision="Refresh matches", action="refresh_trainer_matches", confidence=0.9,
    )
    decision = {"decision_id": "AGD-4"}
    result = asyncio.run(_execute_agent_action(db, candidate, decision))
    assert result["status"] == "matches_refreshed"
    assert result["total_matched"] == 4
    assert len(db["agent_decisions"].updates) == 2


def test_agent_planning_is_read_only_for_resume_uploads():
    class ReadOnlyCollection:
        def __init__(self, result):
            self.result = result

        async def find_one(self, *args, **kwargs):
            return self.result

        async def update_one(self, *args, **kwargs):
            raise AssertionError("planning must not write to the database")

    db = {
        "trainers": ReadOnlyCollection({"status": "new"}),
        "resume_uploads": ReadOnlyCollection({}),
    }
    upload = {
        "upload_id": "UP-1", "trainer_id": "TR-1", "processing_status": "extracted",
        "extracted_data": {"name": "Asha", "skills": ["DevOps"]},
    }
    decision = asyncio.run(agent_orchestrator._resume_evidence_decision(upload))
    assert decision.action == "profile_evidence_ready"
    assert decision.metadata["skill_evidence"] == ["DevOps"]
