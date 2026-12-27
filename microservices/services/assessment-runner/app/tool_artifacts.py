"""Bounded, read-only checks for common DevOps submission artifacts.

These checks validate submitted configuration structure. They do not prove a
cloud resource was deployed or that the submitted evidence is authentic; those
claims require a live, read-only provider adapter or instructor review.
"""
from __future__ import annotations

import json
import re
from typing import Any

import yaml
from yaml.tokens import AliasToken, AnchorToken
from app.kubernetes_manifests import StrictSafeLoader
from app.microservices_validation_agent import MicroservicesValidationAgent


MAX_ARTIFACT_BYTES = 1_000_000
PATH_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z_][A-Za-z0-9_-]*|\.[0-9]+)*$")
DOCKER_INSTRUCTIONS = {
    "ADD", "ARG", "CMD", "COPY", "ENTRYPOINT", "ENV", "EXPOSE", "FROM", "HEALTHCHECK",
    "LABEL", "MAINTAINER", "ONBUILD", "RUN", "SHELL", "STOPSIGNAL", "USER", "VOLUME", "WORKDIR",
}
SUPPORTED_TOOL_CHECKS = {
    "json_valid", "json_path_equals", "yaml_valid", "yaml_path_equals",
    "ansible_playbook", "prometheus_config", "grafana_dashboard",
    "sonarqube_quality_gate", "terraform_plan_json", "cloudformation_template",
    "dockerfile_structure", "dockerfile_non_root", "docker_compose", "microservices_compose",
}


def validate_tool_artifact(check_type: str, content: bytes, expected: str = "") -> tuple[bool, str]:
    """Validate a known artifact format without executing learner content."""
    if len(content) > MAX_ARTIFACT_BYTES:
        return False, "Artifact exceeds the 1 MB validation limit"
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return False, "Artifact is not UTF-8 text"

    if check_type in {"dockerfile_structure", "dockerfile_non_root"}:
        return _validate_dockerfile(text, check_type)

    try:
        if check_type in {"json_valid", "json_path_equals", "grafana_dashboard", "sonarqube_quality_gate", "terraform_plan_json"}:
            value = json.loads(text, object_pairs_hook=_unique_json_object)
        elif check_type in {"yaml_valid", "yaml_path_equals", "ansible_playbook", "prometheus_config", "cloudformation_template", "docker_compose", "microservices_compose"}:
            tokens = list(yaml.scan(text, Loader=StrictSafeLoader))
            if len(tokens) > 50000 or any(isinstance(token, (AliasToken, AnchorToken)) for token in tokens):
                return False, "YAML exceeds parser limits or uses aliases/anchors"
            value = yaml.load(text, Loader=StrictSafeLoader)
        else:
            return False, "Unsupported structured artifact check"
    except (json.JSONDecodeError, yaml.YAMLError, UnicodeError, RecursionError, ValueError, TypeError):
        return False, "Artifact syntax is invalid"

    if check_type in {"json_valid", "yaml_valid"}:
        return True, "Artifact syntax is valid"
    if check_type in {"json_path_equals", "yaml_path_equals"}:
        return _path_equals(value, expected)
    if check_type == "ansible_playbook":
        valid = isinstance(value, list) and bool(value) and all(
            isinstance(play, dict) and isinstance(play.get("tasks", []), list)
            for play in value
        )
        return valid, "Ansible playbook structure is valid" if valid else "Expected a YAML list of plays with task lists"
    if check_type == "prometheus_config":
        jobs = value.get("scrape_configs") if isinstance(value, dict) else None
        valid = isinstance(jobs, list) and bool(jobs)
        if valid:
            for job in jobs:
                if not isinstance(job, dict) or not isinstance(job.get("job_name"), str) or not job["job_name"].strip():
                    valid = False
                    break
                static = job.get("static_configs")
                discovery_keys = ("kubernetes_sd_configs", "file_sd_configs", "ec2_sd_configs",
                    "azure_sd_configs", "consul_sd_configs", "dns_sd_configs", "docker_sd_configs",
                    "gce_sd_configs", "openstack_sd_configs", "marathon_sd_configs", "nerve_sd_configs")
                has_static_targets = (isinstance(static, list) and bool(static) and all(
                    isinstance(item, dict) and isinstance(item.get("targets"), list) and bool(item["targets"])
                    and all(isinstance(target, str) and target.strip() for target in item["targets"])
                    for item in static))
                has_discovery = any(isinstance(job.get(key), list) and bool(job[key]) and
                    all(isinstance(item, dict) for item in job[key]) for key in discovery_keys)
                if not (has_static_targets or has_discovery):
                    valid = False
                    break
        return valid, "Prometheus scrape jobs have names and target discovery" if valid else "Each scrape job needs a name and non-empty static targets or supported service discovery"
    if check_type == "grafana_dashboard":
        dashboard = value.get("dashboard", value) if isinstance(value, dict) else None
        panels = dashboard.get("panels") if isinstance(dashboard, dict) else None
        valid = isinstance(panels, list) and bool(panels) and all(isinstance(panel, dict) for panel in panels)
        has_query = valid and any(isinstance(panel.get("targets"), list) and any(
            isinstance(target, dict) and any(
                (isinstance(target.get(key), str) and target[key].strip()) or
                (isinstance(target.get(key), dict) and bool(target[key]))
                for key in ("expr", "rawSql", "query"))
            for target in panel["targets"]) for panel in panels)
        return has_query, "Grafana dashboard has panels with a configured query" if has_query else "Expected at least one panel with a non-empty query target"
    if check_type == "sonarqube_quality_gate":
        status = (value.get("projectStatus") or {}).get("status") if isinstance(value, dict) else None
        valid = status == "OK"
        return valid, f"SonarQube quality gate status={status or 'missing'}"
    if check_type == "terraform_plan_json":
        valid = (isinstance(value, dict) and isinstance(value.get("format_version"), str)
                 and isinstance(value.get("planned_values"), dict)
                 and isinstance(value.get("resource_changes", []), list))
        return valid, "Terraform plan JSON has the expected top-level structure" if valid else "Expected terraform show -json plan output"
    if check_type == "cloudformation_template":
        resources = value.get("Resources") if isinstance(value, dict) else None
        valid = isinstance(resources, dict) and bool(resources) and all(
            isinstance(item, dict) and isinstance(item.get("Type"), str)
            for item in resources.values()
        )
        return valid, "CloudFormation template has typed resources" if valid else "Expected a Resources map with a Type for every resource"
    if check_type in {"docker_compose", "microservices_compose"}:
        services = value.get("services") if isinstance(value, dict) else None
        valid = isinstance(services, dict) and bool(services)
        if valid:
            for service_name, service in services.items():
                if (not isinstance(service_name, str) or not isinstance(service, dict) or
                        not (isinstance(service.get("image"), str) or isinstance(service.get("build"), (str, dict)))):
                    valid = False
                    break
        if not valid:
            return False, "Expected a services map; each service needs image or build"
        if check_type == "docker_compose":
            return True, "Compose services have image/build sources"
        return MicroservicesValidationAgent.evaluate(services, expected)
    return False, "Unsupported structured artifact check"


def _unique_json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _validate_dockerfile(text: str, check_type: str) -> tuple[bool, str]:
    logical_lines = []
    buffer = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        buffer += (" " if buffer else "") + line.rstrip("\\").strip()
        if line.endswith("\\"):
            continue
        logical_lines.append(buffer)
        buffer = ""
    if buffer:
        return False, "Dockerfile ends with an incomplete continuation"
    instructions = []
    for line in logical_lines:
        match = re.match(r"^([A-Za-z]+)(?:\s+|$)", line)
        if not match or match.group(1).upper() not in DOCKER_INSTRUCTIONS:
            return False, "Dockerfile contains an unrecognized instruction"
        instructions.append((match.group(1).upper(), line[len(match.group(1)):].strip()))
    from_indexes = [index for index, (instruction, _) in enumerate(instructions) if instruction == "FROM"]
    if not from_indexes or any(instruction != "ARG" for instruction, _ in instructions[:from_indexes[0]]):
        return False, "Dockerfile must begin with FROM (optional ARG declarations may precede it)"
    if any(not argument for instruction, argument in instructions if instruction in {"FROM", "RUN", "COPY", "ADD", "WORKDIR", "USER"}):
        return False, "Dockerfile has an instruction missing its required value"
    if check_type == "dockerfile_structure":
        return True, f"Dockerfile instructions are recognized; stages={len(from_indexes)} (image build not executed)"
    users = [argument.split()[0] for instruction, argument in instructions if instruction == "USER" and argument]
    identity = users[-1].split(":", 1)[0].strip() if users else ""
    numeric_identity = identity.isdigit()
    non_root = bool(identity and (int(identity) > 0 if numeric_identity else
        re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*", identity) and identity.casefold() != "root"))
    return non_root, "Final Dockerfile USER is non-root" if non_root else "Dockerfile does not set a final non-root USER"


def _path_equals(document: Any, expected: str) -> tuple[bool, str]:
    path, separator, raw_expected = expected.partition("=")
    if not separator or not PATH_RE.fullmatch(path):
        return False, "Expected value format is path=JSON-value, for example projectStatus.status=\"OK\""
    try:
        wanted = json.loads(raw_expected)
    except json.JSONDecodeError:
        wanted = raw_expected
    current = document
    try:
        for component in path.split("."):
            current = current[int(component)] if isinstance(current, list) else current[component]
    except (KeyError, IndexError, TypeError, ValueError):
        return False, f"Structured field {path} was not found"
    passed = type(current) is type(wanted) and current == wanted
    return passed, f"{path} matched" if passed else f"{path} did not match the expected value"
