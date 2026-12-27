from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.tasks import agent_orchestrator


def test_agent_dispatch_targets_role_worker_and_requires_internal_token(monkeypatch):
    response = Mock()
    response.json.return_value = {"created": 1, "orchestration_id": "ORC-1234567890AB"}
    post = Mock(return_value=response)
    monkeypatch.setattr(agent_orchestrator, "settings", SimpleNamespace(INTERNAL_SERVICE_TOKEN="secret"))
    monkeypatch.setattr(agent_orchestrator.httpx, "post", post)

    orchestration_id = "ORC-1234567890AB"
    result = agent_orchestrator._run_agent("client_requirement_agent", "http://client-agent", 25, True, orchestration_id)

    assert post.call_args.args[0].endswith("/agents/client_requirement_agent/run")
    assert post.call_args.kwargs["params"] == {"limit": 25, "dry_run": True, "orchestration_id": orchestration_id}
    assert post.call_args.kwargs["headers"] == {"X-Internal-Service-Token": "secret"}
    assert post.call_args.kwargs["timeout"].read == 90
    response.raise_for_status.assert_called_once_with()
    assert result == {"created": 1, "orchestration_id": orchestration_id}


@pytest.fixture
def run_lock(monkeypatch):
    lock = Mock()
    monkeypatch.setattr(agent_orchestrator, "_acquire_run_lock", lambda: lock)
    return lock


def test_scheduled_orchestrator_runs_each_configured_worker(monkeypatch, run_lock):
    services = {"client_requirement_agent": "http://client-agent", "payment_control_agent": "http://payment-agent"}
    monkeypatch.setattr(agent_orchestrator, "settings", SimpleNamespace(agent_services=services))
    monkeypatch.setattr(
        agent_orchestrator,
        "_run_agent",
        lambda *args: {"created": 1, "executed": 1, "orchestration_id": args[-1]},
    )

    result = agent_orchestrator.run_agent_orchestrator.run(dry_run=False)

    assert result["roles_run"] == 2
    assert result["created"] == 2
    assert result["executed"] == 2
    assert result["orchestration_id"].startswith("ORC-")
    assert len(result["orchestration_id"]) == 16
    run_lock.release.assert_called_once_with()


def test_one_failed_role_does_not_rerun_the_roles_that_succeeded(monkeypatch, run_lock):
    services = {"client_requirement_agent": "http://client-agent", "payment_control_agent": "http://payment-agent"}
    calls = []

    def run_agent(role, *args):
        calls.append(role)
        if role == "payment_control_agent":
            raise RuntimeError("worker down")
        return {"created": 1, "orchestration_id": args[-1]}

    monkeypatch.setattr(agent_orchestrator, "settings", SimpleNamespace(agent_services=services))
    monkeypatch.setattr(agent_orchestrator, "_run_agent", run_agent)

    result = agent_orchestrator.run_agent_orchestrator.run(dry_run=False)

    assert sorted(calls) == sorted(services)
    assert result["success"] is False
    assert result["roles_run"] == 1
    assert result["failures"] == {"payment_control_agent": "worker down"}
    run_lock.release.assert_called_once_with()


def test_run_is_skipped_while_the_previous_run_holds_the_lock(monkeypatch):
    monkeypatch.setattr(agent_orchestrator, "_acquire_run_lock", lambda: None)
    monkeypatch.setattr(agent_orchestrator, "_run_agent", Mock(side_effect=AssertionError("must not dispatch")))

    result = agent_orchestrator.run_agent_orchestrator.run(dry_run=False)

    assert result["skipped"] is True


def test_run_lock_is_non_blocking_and_expires_before_the_next_beat(monkeypatch):
    lock = Mock()
    lock.acquire.return_value = False
    client = Mock()
    client.lock.return_value = lock
    from_url = Mock(return_value=client)
    monkeypatch.setattr(agent_orchestrator, "settings", SimpleNamespace(REDIS_URL="redis://redis:6379"))
    monkeypatch.setattr(agent_orchestrator.redis.Redis, "from_url", from_url)

    assert agent_orchestrator._acquire_run_lock() is None
    from_url.assert_called_once_with("redis://redis:6379")
    assert client.lock.call_args.kwargs["blocking"] is False
    assert client.lock.call_args.kwargs["timeout"] < 300
