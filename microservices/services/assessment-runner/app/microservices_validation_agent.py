"""Deterministic architecture checks for submitted microservice topology.

This specialist checks only declared artifacts. Compose files cannot prove
independent ownership, data boundaries, or runtime behavior, so the report
labels a topology as a candidate and leaves those claims to live checks and
instructor-authored evidence.
"""
from __future__ import annotations

import json
from typing import Any


class MicroservicesValidationAgent:
    """Check instructor-declared application service boundaries in Compose."""

    @staticmethod
    def evaluate(services: dict[str, Any], expected: str = "") -> tuple[bool, str]:
        try:
            contract = json.loads(expected) if expected else {}
        except (json.JSONDecodeError, TypeError):
            return False, "Microservice expectations must be valid JSON"
        if not isinstance(contract, dict):
            return False, "Microservice expectations must be a JSON object"

        # These are application services that the assignment expects as
        # separate deployable boundaries. Redis, databases, and brokers belong
        # in dependencies and never satisfy the application-service count.
        required = contract.get("required_services", [])
        minimum = contract.get("minimum_services", 2)
        dependencies = contract.get("required_dependencies", {})
        healthchecks = contract.get("require_healthchecks", [])
        forbid_privileged = contract.get("forbid_privileged", True)
        forbid_host_socket = contract.get("forbid_host_docker_socket", True)
        if (not isinstance(required, list) or len(required) < 2 or
                any(not isinstance(item, str) or not item for item in required) or len(set(required)) != len(required) or
                isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < len(required) or minimum > 100 or
                not isinstance(dependencies, dict) or not isinstance(healthchecks, list) or
                any(not isinstance(item, str) or not item for item in healthchecks) or
                not isinstance(forbid_privileged, bool) or not isinstance(forbid_host_socket, bool)):
            return False, ("Architecture contract is incomplete: list at least two distinct required_services "
                           "that are application boundaries; infrastructure dependencies do not count")

        missing = sorted(set(required) - set(services))
        if len(services) < minimum:
            return False, (f"classification=monolith_or_insufficient_service_split; Compose defines "
                           f"{len(services)} services; at least {minimum} are required")
        if missing:
            return False, ("classification=monolith_or_insufficient_service_split; expected independent "
                           "application services missing: " + ", ".join(missing[:10]))

        deployment_definitions = {
            name: _deployment_definition(services[name]) for name in required
        }
        if len(set(deployment_definitions.values())) != len(deployment_definitions):
            duplicates = sorted({signature for signature in deployment_definitions.values()
                                 if list(deployment_definitions.values()).count(signature) > 1})
            names = [name for name, signature in deployment_definitions.items() if signature in duplicates]
            return False, ("classification=monolith_or_insufficient_service_split; expected application "
                           "services share the same image/build and process command: " + ", ".join(names[:10]))

        problems = []
        for service_name, wanted_dependencies in dependencies.items():
            if service_name not in services or not isinstance(wanted_dependencies, list) or any(
                    not isinstance(item, str) or not item for item in wanted_dependencies):
                return False, "Required dependency map must name existing services and dependency lists"
            declared = services[service_name].get("depends_on", [])
            if isinstance(declared, dict):
                declared = list(declared)
            if not isinstance(declared, list):
                declared = []
            absent = sorted(set(wanted_dependencies) - set(declared))
            if absent:
                problems.append(f"{service_name} is missing dependencies: {', '.join(absent[:6])}")
        for service_name in healthchecks:
            if service_name not in services:
                problems.append(f"health-check target {service_name} is missing")
            elif not isinstance(services[service_name].get("healthcheck"), dict):
                problems.append(f"{service_name} has no Compose healthcheck")
        if forbid_privileged:
            privileged = [name for name, service in services.items() if service.get("privileged") is True]
            if privileged:
                problems.append("privileged containers found: " + ", ".join(sorted(privileged)[:6]))
        if forbid_host_socket:
            socket_mounts = []
            for name, service in services.items():
                mounts = service.get("volumes", [])
                if isinstance(mounts, list) and any(
                        isinstance(mount, str) and "/var/run/docker.sock" in mount for mount in mounts):
                    socket_mounts.append(name)
            if socket_mounts:
                problems.append("Docker socket mounted by: " + ", ".join(sorted(socket_mounts)[:6]))
        if problems:
            return False, "classification=multi_service_candidate; " + "; ".join(problems)[:850]
        return True, (f"classification=multi_service_candidate; Compose declares {len(required)} required "
                      f"application boundaries and {len(services)} total services; dependency edges, "
                      "health checks, and enabled safety constraints passed. Runtime independence still "
                      "requires separate live deployment evidence.")


def _deployment_definition(service: dict[str, Any]) -> str:
    """Build a stable signature to catch duplicate app services in Compose."""
    build = service.get("build")
    if isinstance(build, str):
        build_identity: Any = {"context": build}
    elif isinstance(build, dict):
        build_identity = {key: build.get(key) for key in ("context", "dockerfile", "target", "args")
                          if build.get(key) is not None}
    else:
        build_identity = None
    return json.dumps({
        "image": service.get("image"),
        "build": build_identity,
        "entrypoint": service.get("entrypoint"),
        "command": service.get("command"),
    }, sort_keys=True, separators=(",", ":"), default=str)
