import asyncio
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

from pymongo.errors import DuplicateKeyError

from shared import agent_runtime as runtime
from shared.agent_runtime import AgentDecisionCreate


class Decisions:
    """Records agent_decisions writes; claims always succeed."""

    def __init__(self, existing=None):
        self.updates = []
        self.existing = existing

    async def update_one(self, query, update):
        self.updates.append((query, update))
        return SimpleNamespace(modified_count=1, matched_count=1)

    async def insert_one(self, doc):
        if self.existing is not None:
            raise DuplicateKeyError("duplicate")
        self.existing = dict(doc)

    async def find_one(self, query, projection=None):
        return dict(self.existing) if self.existing else None


def matching_candidate():
    return AgentDecisionCreate(
        agent_role="trainer_matching_agent", entity_type="requirement", entity_id="REQ-1",
        decision="Refresh matches", action="refresh_trainer_matches", confidence=0.9,
    )


def run_failing_refresh(monkeypatch, decision, status="matching_service_unavailable"):
    async def failing_tool(db, candidate):
        return {"success": False, "tool": "refresh_trainer_matches", "status": status}

    monkeypatch.setattr(runtime, "_execute_matching_tool", failing_tool)
    decisions = Decisions()
    asyncio.run(runtime._execute_agent_action({"agent_decisions": decisions}, matching_candidate(), decision))
    return decisions


def test_failed_action_schedules_backoff_and_claim_respects_it(monkeypatch):
    decisions = run_failing_refresh(monkeypatch, {"decision_id": "AGD-1", "status": "planned"})
    claim_query, claim_update = decisions.updates[0]
    assert claim_update["$inc"] == {"execution_attempts": 1}
    assert "execution_started_at" in claim_update["$set"]
    failed_clause = next(item for item in claim_query["$or"] if item["status"] == "execution_failed")
    assert "$gt" in failed_clause["next_retry_at"]["$not"]
    final = decisions.updates[-1][1]["$set"]
    assert final["status"] == "execution_failed"
    assert final["last_error"] == "matching_service_unavailable"
    assert final["next_retry_at"] - final["execution_finished_at"] == timedelta(minutes=5)

    third = run_failing_refresh(monkeypatch, {"decision_id": "AGD-1", "status": "execution_failed", "execution_attempts": 2})
    final = third.updates[-1][1]["$set"]
    assert final["next_retry_at"] - final["execution_finished_at"] == timedelta(minutes=60)


def test_fifth_failure_is_abandoned_with_last_error(monkeypatch):
    decisions = run_failing_refresh(
        monkeypatch, {"decision_id": "AGD-1", "status": "execution_failed", "execution_attempts": 4},
    )
    final = decisions.updates[-1][1]["$set"]
    assert final["status"] == "execution_abandoned"
    assert final["next_retry_at"] is None
    assert final["last_error"] == "matching_service_unavailable"


def test_non_retryable_outcome_is_terminal_on_first_attempt(monkeypatch):
    decisions = run_failing_refresh(monkeypatch, {"decision_id": "AGD-1", "status": "planned"}, "requirement_not_found")
    final = decisions.updates[-1][1]["$set"]
    assert final["status"] == "execution_abandoned"
    assert final["last_error"] == "requirement_not_found"


def test_duplicate_decision_is_not_retried_before_its_backoff_passes():
    now = runtime._now()
    candidate = matching_candidate()
    waiting = Decisions({"status": "execution_failed", "next_retry_at": now + timedelta(minutes=5)})
    assert asyncio.run(runtime._log_decision({"agent_decisions": waiting}, candidate, True)) is None
    due = Decisions({"status": "execution_failed", "next_retry_at": now - timedelta(seconds=1)})
    assert asyncio.run(runtime._log_decision({"agent_decisions": due}, candidate, True))["status"] == "execution_failed"
    abandoned = Decisions({"status": "execution_abandoned", "next_retry_at": None})
    assert asyncio.run(runtime._log_decision({"agent_decisions": abandoned}, candidate, True)) is None


def test_stale_executing_claim_is_reclaimed_after_its_lease():
    now = runtime._now()
    candidate = matching_candidate()
    running = Decisions({"status": "executing", "execution_started_at": now - timedelta(minutes=5)})
    assert asyncio.run(runtime._log_decision({"agent_decisions": running}, candidate, True)) is None
    stale = Decisions({"status": "executing", "execution_started_at": now - timedelta(minutes=16)})
    assert asyncio.run(runtime._log_decision({"agent_decisions": stale}, candidate, True))["status"] == "executing"


def test_claim_matches_stale_executing_rows_and_counts_the_lost_attempt(monkeypatch):
    called = []

    async def tool(db, candidate):
        called.append(candidate)
        return {"success": True, "tool": "refresh_trainer_matches", "status": "matches_refreshed"}

    monkeypatch.setattr(runtime, "_execute_matching_tool", tool)
    decisions = Decisions()
    stale = {"decision_id": "AGD-1", "status": "executing", "execution_attempts": 5}
    result = asyncio.run(runtime._execute_agent_action({"agent_decisions": decisions}, matching_candidate(), stale))
    claim_query, claim_update = decisions.updates[0]
    executing_clause = next(item for item in claim_query["$or"] if item["status"] == "executing")
    lease_cutoff = executing_clause["execution_started_at"]["$not"]["$gt"]
    assert claim_update["$set"]["execution_started_at"] - lease_cutoff == timedelta(minutes=15)
    # The crashed claim already used the final attempt, so the tool is not run again.
    assert not called
    assert result["status"] == "execution_lease_expired"
    assert decisions.updates[-1][1]["$set"]["status"] == "execution_abandoned"


def test_llm_backlog_is_filtered_to_the_worker_role_and_skips_backed_off_rows():
    seen = {}

    class Cursor:
        def sort(self, *args):
            return self

        def limit(self, *args):
            return self

        async def to_list(self, *args):
            return []

    class Collection:
        def find(self, query, projection=None):
            seen["query"] = query
            return Cursor()

    asyncio.run(runtime._pending_llm_decisions({"agent_decisions": Collection()}, "commercial_agent"))
    assert seen["query"]["agent_role"] == {"$in": ["commercial_agent"]}
    assert "$gt" in seen["query"]["metadata.llm_next_retry_at"]["$not"]
    assert seen["query"]["metadata.llm_attempts"] == {"$not": {"$gte": runtime.AGENTIC_WORDING_MAX_ATTEMPTS}}


def test_unusable_llm_result_is_persisted_with_backoff(monkeypatch):
    monkeypatch.setattr(runtime, "_requirements_service_request", AsyncMock(return_value={"generation_mode": "ai"}))
    async def wording(decisions):
        return {}

    monkeypatch.setattr(runtime, "_fetch_agentic_wording", wording)
    monkeypatch.setattr(runtime, "_pending_llm_decisions", AsyncMock(return_value=[]))
    decisions = Decisions()
    db = {
        "automation_settings": SimpleNamespace(find_one=AsyncMock(return_value={"value": "ai"})),
        "agent_decisions": decisions,
    }
    items = [{"agent_role": "commercial_agent", "entity_id": "REQ-1", "decision_id": "AGD-9",
              "metadata": {"llm_attempts": 1}}]
    asyncio.run(runtime._attach_agentic_wording(db, items, False, "commercial_agent"))
    runtime._pending_llm_decisions.assert_awaited_once_with(db, "commercial_agent")
    query, update = decisions.updates[0]
    assert query == {"decision_id": "AGD-9"}
    marker = update["$set"]
    assert marker["metadata.llm_status"] == "unavailable"
    assert marker["metadata.llm_attempts"] == 2
    assert marker["metadata.llm_next_retry_at"] - marker["updated_at"] == timedelta(minutes=60)


def test_booking_executor_is_imported_from_the_shared_package():
    class Tasks:
        async def find_one(self, *args, **kwargs):
            return None

    candidate = AgentDecisionCreate(
        agent_role="travel_logistics_agent", entity_type="travel_booking", entity_id="BT-1",
        decision="Execute booking", action="execute_booking_with_phonepe", confidence=0.95,
    )
    result = asyncio.run(runtime._execute_booking_with_phonepe({"travel_booking_tasks": Tasks()}, candidate))
    # Booking is held for the finance approval gate before any provider call.
    assert result["status"] == "pending_payment_approval"


def test_trainer_activation_decision_is_deduplicated_across_runs(monkeypatch):
    async def resume_upload(*args, **kwargs):
        return {"upload": {"upload_id": "UP-1", "extracted_data": {"name": "Asha", "skills": ["Docker"]}}}

    async def trainer_state(*args, **kwargs):
        return {"trainer": {}}

    monkeypatch.setattr(runtime, "_resume_evidence_service_request", resume_upload)
    monkeypatch.setattr(runtime, "_trainer_service_request", trainer_state)
    class Lookup:
        def __init__(self, result):
            self.result = result

        async def find_one(self, *args, **kwargs):
            return self.result

    profile = {
        "owner_user_id": "U-1", "resume_upload_id": "UP-1", "status": "pending_review",
        "profile_name": "Asha", "email": "asha@example.com", "domains": ["DevOps"], "skills": ["Docker"],
    }
    first = asyncio.run(runtime._trainer_application_decision(profile))
    second = asyncio.run(runtime._trainer_application_decision(profile))
    assert first.action == "activate_trainer_profile"
    assert first.metadata == second.metadata

    class Inserts:
        def __init__(self):
            self.ids = set()

        async def insert_one(self, doc):
            if doc["_id"] in self.ids:
                raise DuplicateKeyError("duplicate")
            self.ids.add(doc["_id"])

    db = {"agent_decisions": Inserts()}
    assert asyncio.run(runtime._log_decision(db, first, True)) is not None
    assert asyncio.run(runtime._log_decision(db, second, True)) is None
