import json

from app.tool_artifacts import validate_tool_artifact


def test_microservices_compose_checks_required_services_edges_and_healthchecks():
    compose = b"""
services:
  gateway:
    image: example/gateway:1
    depends_on:
      api:
        condition: service_healthy
    healthcheck:
      test: [CMD, curl, -f, http://localhost/health]
  api:
    image: example/api:1
    healthcheck:
      test: [CMD, curl, -f, http://localhost/health]
"""
    expected = json.dumps({
        "required_services": ["gateway", "api"],
        "minimum_services": 2,
        "required_dependencies": {"gateway": ["api"]},
        "require_healthchecks": ["gateway", "api"],
    })

    passed, evidence = validate_tool_artifact("microservices_compose", compose, expected)

    assert passed is True
    assert "2 required application boundaries" in evidence


def test_microservices_compose_fails_when_required_service_is_missing():
    compose = b"services:\n  gateway:\n    image: example/gateway:1\n"
    expected = json.dumps({"required_services": ["gateway", "billing"], "minimum_services": 2})

    passed, evidence = validate_tool_artifact("microservices_compose", compose, expected)

    assert passed is False
    assert "billing" in evidence


def test_microservices_compose_rejects_privileged_services_and_docker_socket():
    compose = b"""
services:
  api:
    build: .
    privileged: true
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
  worker:
    image: example/worker:1
"""
    expected = json.dumps({"required_services": ["api", "worker"], "minimum_services": 2})

    passed, evidence = validate_tool_artifact("microservices_compose", compose, expected)

    assert passed is False
    assert "privileged" in evidence
    assert "Docker socket" in evidence


def test_microservices_compose_rejects_string_boolean_policy_values():
    compose = b"services:\n  api:\n    image: example/api:1\n  worker:\n    image: example/worker:1\n"

    passed, evidence = validate_tool_artifact(
        "microservices_compose", compose,
        '{"required_services":["api","worker"],"minimum_services":2,"forbid_privileged":"false"}')

    assert passed is False
    assert "Architecture contract is incomplete" in evidence


def test_microservices_compose_requires_named_services_for_live_coverage():
    compose = b"services:\n  api:\n    image: example/api:1\n  worker:\n    image: example/worker:1\n"

    passed, evidence = validate_tool_artifact("microservices_compose", compose, '{"minimum_services":2}')

    assert passed is False
    assert "at least two" in evidence


def test_microservices_agent_flags_monolith_when_only_one_expected_app_boundary_is_present():
    compose = b"""
services:
  api:
    build: .
  redis:
    image: redis:7
"""
    expected = json.dumps({
        "minimum_services": 2,
        "required_services": ["api", "worker"],
        "required_dependencies": {},
        "require_healthchecks": [],
    })

    passed, evidence = validate_tool_artifact("microservices_compose", compose, expected)

    assert passed is False
    assert "monolith_or_insufficient_service_split" in evidence
    assert "worker" in evidence


def test_microservices_agent_flags_duplicate_build_and_process_as_not_independent_services():
    compose = b"""
services:
  accounts:
    build: .
  billing:
    build: .
  redis:
    image: redis:7
"""
    expected = json.dumps({
        "minimum_services": 3,
        "required_services": ["accounts", "billing"],
        "required_dependencies": {},
        "require_healthchecks": [],
    })

    passed, evidence = validate_tool_artifact("microservices_compose", compose, expected)

    assert passed is False
    assert "same image/build and process command" in evidence
    assert "accounts" in evidence and "billing" in evidence
