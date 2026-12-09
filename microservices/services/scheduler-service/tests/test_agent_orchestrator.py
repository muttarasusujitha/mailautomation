from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.tasks import agent_orchestrator


def test_agent_dispatch_targets_role_worker_and_requires_internal_token(monkeypatch):
    response = Mock()
    response.json.return_value = {"created": 1}
    post = Mock(return_value=response)
    monkeypatch.setattr(agent_orchestrator, "settings", SimpleNamespace(INTERNAL_SERVICE_TOKEN="secret"))
    monkeypatch.setattr(agent_orchestrator.httpx, "post", post)

    result = agent_orchestrator._run_agent("client_requirement_agent", "http://client-agent", 25, True)

    assert post.call_args.args[0].endswith("/agents/client_requirement_agent/run")
    assert post.call_args.kwargs["params"] == {"limit": 25, "dry_run": True}
    assert post.call_args.kwargs["headers"] == {"X-Internal-Service-Token": "secret"}
    response.raise_for_status.assert_called_once_with()
    assert result == {"created": 1}


def test_scheduled_orchestrator_runs_each_configured_worker(monkeypatch):
    services = {"client_requirement_agent": "http://client-agent", "payment_control_agent": "http://payment-agent"}
    monkeypatch.setattr(agent_orchestrator, "settings", SimpleNamespace(agent_services=services))
    monkeypatch.setattr(agent_orchestrator, "_run_agent", lambda *args: {"created": 1, "executed": 1})

    result = agent_orchestrator.run_agent_orchestrator.run(dry_run=False)

    assert result["roles_run"] == 2
    assert result["created"] == 2
    assert result["executed"] == 2
