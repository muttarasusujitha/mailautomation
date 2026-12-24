"""Read-only checks against learner-scoped Kubernetes namespaces."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.container_validation_agent import ALLOWED_PARAMETERS, ContainerValidationAgent
from app.security_validation_agent import SecurityValidationAgent
from app.observability_validation_agent import ObservabilityValidationAgent

app = FastAPI(title="TrainerSync Kubernetes verifier", docs_url=None, redoc_url=None)
CHECK_TYPES = {
    "deployment_ready", "deployment_pods_healthy", "service_endpoints",
    "service_load_balancer", "job_complete", "ingress_ready", "nodes_ready",
    "deployment_has_probes", "deployment_pod_security", "network_policy_present",
    "service_account_token_automount_disabled", "container_parameters_match",
    "prometheus_targets_healthy", "prometheus_alert_rule_loaded",
}
CHECK_GATES = {"kubernetes_workloads", "microservices_runtime", "security", "observability", "reliability"}
_clients = None


class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    title: str = Field(min_length=1, max_length=120)
    check_type: str
    gate: str = Field(default="kubernetes_workloads", pattern=r"^(kubernetes_workloads|microservices_runtime|security|observability|reliability)$")
    name: str = Field(pattern=r"^[a-z0-9](?:[-a-z0-9]*[a-z0-9]){0,61}$")
    minimum: int = Field(default=1, ge=1, le=100)
    container_name: str = Field(default="", max_length=63)
    parameters: dict[str, str] = Field(default_factory=dict)
    expected_value: str = Field(default="", max_length=120)


class CheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: str = Field(min_length=1, max_length=120)
    learner_id: str = Field(min_length=1, max_length=120)
    namespace: str = Field(pattern=r"^tscap-[a-f0-9]{20}$")
    checks: list[Check] = Field(min_length=1, max_length=20)


def learner_namespace(course_id: str, learner_id: str) -> str:
    digest = hashlib.sha256(f"{course_id}:{learner_id}".encode("utf-8")).hexdigest()[:20]
    return "tscap-" + digest


def _get_clients():
    global _clients
    if _clients is None:
        from kubernetes import client, config
        config.load_incluster_config()
        _clients = {"apps": client.AppsV1Api(), "core": client.CoreV1Api(),
            "batch": client.BatchV1Api(), "networking": client.NetworkingV1Api()}
    return _clients


@app.get("/health")
def health():
    token_ready = len(os.getenv("KUBERNETES_VERIFIER_TOKEN", "")) >= 32
    return {"status": "ready" if token_ready else "blocked", "read_only": True}


@app.post("/internal/v1/check")
def check_cluster(payload: CheckRequest, authorization: str = Header(default="")):
    token = os.getenv("KUBERNETES_VERIFIER_TOKEN", "")
    if len(token) < 32 or not hmac.compare_digest(authorization, "Bearer " + token):
        raise HTTPException(401, "Kubernetes verifier authorization failed")
    if payload.namespace != learner_namespace(payload.course_id, payload.learner_id):
        raise HTTPException(403, "Namespace does not belong to this learner and course")
    if len({row.id for row in payload.checks}) != len(payload.checks):
        raise HTTPException(400, "Kubernetes check IDs must be unique")
    if any(row.check_type not in CHECK_TYPES for row in payload.checks):
        raise HTTPException(400, "Unsupported Kubernetes resource check")
    for row in payload.checks:
        if row.check_type == "container_parameters_match":
            if (not re.fullmatch(r"[a-z0-9](?:[-a-z0-9]*[a-z0-9]){0,62}", row.container_name) or
                    not row.parameters or not set(row.parameters).issubset(ALLOWED_PARAMETERS) or
                    any(not value or len(value) > 500 or any(ord(char) < 33 for char in value)
                        for value in row.parameters.values())):
                raise HTTPException(400, "Container checks need one named container and explicit expected parameter values")
            if "container_port" in row.parameters and (
                    not row.parameters["container_port"].isdigit() or
                    not 1 <= int(row.parameters["container_port"]) <= 65535):
                raise HTTPException(400, "Expected container port must be between 1 and 65535")
        if row.check_type in {"prometheus_targets_healthy", "prometheus_alert_rule_loaded"} and (
                row.gate != "observability" or not row.expected_value.strip() or
                any(ord(char) < 33 for char in row.expected_value)):
            raise HTTPException(400, "Prometheus checks need the observability gate and an exact job or alert name")
        if row.check_type in {"deployment_pod_security", "network_policy_present",
                              "service_account_token_automount_disabled"} and row.gate != "security":
            raise HTTPException(400, "Kubernetes security checks must use the security gate")
        if row.check_type in {"prometheus_targets_healthy", "prometheus_alert_rule_loaded"} and row.gate != "observability":
            raise HTTPException(400, "Prometheus checks must use the observability gate")
    try:
        clients = _get_clients()
    except Exception as exc:
        raise HTTPException(503, "Kubernetes API connection is unavailable") from exc
    results = []
    for row in payload.checks:
        try:
            passed, evidence = _run_check(clients, payload.namespace, row)
            status = "passed" if passed else "failed"
            results.append({"id": row.id, "title": row.title, "gate": row.gate, "status": status,
                "evidence": evidence, "finding": None if passed else _finding(row, evidence)})
        except Exception as exc:
            status = getattr(exc, "status", None)
            results.append({"id": row.id, "title": row.title, "status": "failed" if status == 404 else "error",
                "evidence": "Kubernetes API check failed: " + ("resource not found" if status == 404 else type(exc).__name__),
                "finding": ({"code": "K8S_RESOURCE_NOT_FOUND", "severity": "high",
                    "summary": f"{row.check_type} target {row.name} was not found in the learner namespace.",
                    "next_step": "Check the resource name, namespace, and whether the deployment applied the expected object."}
                    if status == 404 else {"code": "K8S_VERIFIER_ERROR", "severity": "error",
                    "summary": "The Kubernetes API did not return a reliable result for this check.",
                    "next_step": "Check verifier connectivity and read-only RBAC, then rerun. This result is not a pass."})})
    return {"status": "completed", "namespace": payload.namespace, "results": results}


def _finding(check: Check, evidence: str) -> dict[str, str]:
    """Give deterministic next steps based on observed resource state, not an LLM guess."""
    normalized = evidence.lower()
    if check.check_type == "deployment_pods_healthy":
        if "imagepullbackoff" in normalized or "errimagepull" in normalized:
            return {"code": "K8S_IMAGE_PULL", "severity": "high",
                "summary": "A pod cannot pull its configured container image.",
                "next_step": "Verify image repository and tag, registry reachability, and namespace image-pull credentials."}
        if "crashloopbackoff" in normalized or "backoff" in normalized:
            return {"code": "K8S_RESTART_LOOP", "severity": "high",
                "summary": "A pod is repeatedly restarting or backing off.",
                "next_step": "Inspect the pod's previous container logs and exit code, then check startup configuration and probes."}
        if "oomkilled" in normalized:
            return {"code": "K8S_OOM_KILLED", "severity": "high",
                "summary": "A container was terminated after exceeding its memory limit.",
                "next_step": "Review the observed memory limit and workload usage; adjust requests or limits only after measuring usage."}
        if "failedscheduling" in normalized:
            return {"code": "K8S_SCHEDULING", "severity": "high",
                "summary": "The scheduler could not place one or more pods.",
                "next_step": "Inspect pod events for capacity, affinity, taint, and resource-request constraints."}
        return {"code": "K8S_POD_NOT_READY", "severity": "high",
            "summary": "One or more selected deployment pods are not Ready.",
            "next_step": "Inspect readiness-probe results, pod conditions, and namespace events."}
    findings = {
        "deployment_pod_security": ("K8S_POD_SECURITY_POLICY", "The workload does not meet the configured pod security requirements.",
            "Set runAsNonRoot, disable privilege escalation, use a read-only root filesystem, drop all capabilities, and keep containers unprivileged."),
        "network_policy_present": ("K8S_NETWORK_POLICY_INCOMPLETE", "The named learner-scoped NetworkPolicy is missing or has no effective ingress or egress policy type.",
            "Add an instructor-approved NetworkPolicy that selects the intended learner workload and declares the required ingress or egress policy type and rules."),
        "service_account_token_automount_disabled": ("K8S_SERVICE_ACCOUNT_TOKEN_MOUNTED", "The workload does not explicitly disable automatic service-account token mounting.",
            "Set automountServiceAccountToken: false on the workload pod spec unless the assignment requires a service-account token."),
        "prometheus_targets_healthy": ("PROMETHEUS_TARGET_UNHEALTHY", "The exact configured Prometheus job did not have the required healthy targets.",
            "Check the named learner-local Prometheus service, the configured job name, service discovery, and target health."),
        "prometheus_alert_rule_loaded": ("PROMETHEUS_ALERT_RULE_MISSING", "The exact configured alert rule was not found in Prometheus loaded rules.",
            "Check the alert rule name, rule file, and Prometheus rule reload status in the learner namespace."),
        "deployment_ready": ("K8S_ROLLOUT_INCOMPLETE", "The deployment has not observed the requested ready rollout.",
            "Compare desired, updated, available, and ready replicas; inspect pod events and rollout conditions."),
        "service_endpoints": ("K8S_NO_SERVICE_ENDPOINTS", "The service has fewer ready endpoints than required.",
            "Check the Service selector against pod labels and confirm matching pods are Ready."),
        "service_load_balancer": ("K8S_LOAD_BALANCER_UNASSIGNED", "The service has no assigned load-balancer address.",
            "Check the cluster load-balancer controller, cloud permissions, subnet configuration, and service events."),
        "job_complete": ("K8S_JOB_INCOMPLETE", "The job has not reached the required successful completion count.",
            "Inspect job status and pod events; review the container exit code and configured retry/backoff limits."),
        "ingress_ready": ("K8S_INGRESS_UNASSIGNED", "The ingress has no assigned load-balancer address.",
            "Check the ingress class and controller status, then inspect ingress events and external DNS configuration."),
        "nodes_ready": ("K8S_NODES_NOT_READY", "The cluster has fewer Ready schedulable nodes than required.",
            "Inspect node conditions and capacity; check autoscaler, networking, and provider events."),
    }
    code, summary, next_step = findings.get(check.check_type, ("K8S_CHECK_FAILED", "The observed Kubernetes condition did not meet the assessment requirement.",
        "Review the measured evidence against the instructor's requirement and correct the observed resource state."))
    return {"code": code, "severity": "high", "summary": summary, "next_step": next_step}


def _run_check(clients: dict[str, Any], namespace: str, check: Check) -> tuple[bool, str]:
    if check.check_type in {"prometheus_targets_healthy", "prometheus_alert_rule_loaded"}:
        return ObservabilityValidationAgent.evaluate(namespace, check)
    if check.check_type == "container_parameters_match":
        deployment = clients["apps"].read_namespaced_deployment(check.name, namespace)
        containers = [item for item in (deployment.spec.template.spec.containers or [])
                      if item.name == check.container_name]
        if len(containers) != 1:
            return False, f"Deployment {check.name}: expected exactly one container named {check.container_name}; found {len(containers)}"
        container = containers[0]
        observed = {
            "image": str(container.image or ""),
            "container_port": {str(item.container_port) for item in (container.ports or []) if item.container_port},
            "requests.cpu": str((container.resources.requests or {}).get("cpu", "")) if container.resources else "",
            "limits.cpu": str((container.resources.limits or {}).get("cpu", "")) if container.resources else "",
            "requests.memory": str((container.resources.requests or {}).get("memory", "")) if container.resources else "",
            "limits.memory": str((container.resources.limits or {}).get("memory", "")) if container.resources else "",
        }
        mismatches = ContainerValidationAgent.compare_parameters(check.parameters, observed)
        if "image" in check.parameters:
            selector = deployment.spec.selector.match_labels or {}
            label_selector = ",".join(f"{key}={value}" for key, value in sorted(selector.items()))
            pods = clients["core"].list_namespaced_pod(namespace, label_selector=label_selector).items if label_selector else []
            runtime_rows = [(pod, status) for pod in pods for status in (pod.status.container_statuses or [])
                            if status.name == check.container_name]
            expected_image = check.parameters["image"]
            ready_matches = [(pod, status) for pod, status in runtime_rows
                if status.ready and str(status.image or "") == expected_image and
                ("@sha256:" not in expected_image or expected_image.split("@", 1)[1] in str(status.image_id or ""))]
            if not pods or len(runtime_rows) != len(pods) or len(ready_matches) != len(pods):
                mismatches.append(f"live container image/readiness: matching ready pods={len(ready_matches)}/{len(pods)}; expected image={expected_image}")
        evidence = (f"Container {check.container_name} in deployment {check.name}: " +
            ("all configured parameters matched live deployment state" if not mismatches else "; ".join(mismatches[:8])))
        return not mismatches, evidence[:900]
    if check.check_type == "network_policy_present":
        item = clients["networking"].read_namespaced_network_policy(check.name, namespace)
        return SecurityValidationAgent.network_policy_present(item)
    if check.check_type in {"deployment_has_probes", "deployment_pod_security", "service_account_token_automount_disabled"}:
        deployment = clients["apps"].read_namespaced_deployment(check.name, namespace)
        pod_spec = deployment.spec.template.spec
        containers = pod_spec.containers or []
        if check.check_type == "service_account_token_automount_disabled":
            return SecurityValidationAgent.service_account_token_disabled(deployment)
        if not containers:
            return False, f"Deployment {check.name}: no containers found"
        if check.check_type == "deployment_has_probes":
            missing = [container.name or "unnamed" for container in containers
                       if not container.readiness_probe or not container.liveness_probe]
            return not missing, f"Deployment {check.name}: containers missing readiness/liveness probes={','.join(missing) or 'none'}"
        passed, evidence = SecurityValidationAgent.deployment_pod_security(deployment)
        return passed, f"Deployment {check.name}: {evidence}"
    if check.check_type == "deployment_ready":
        item = clients["apps"].read_namespaced_deployment(check.name, namespace)
        status, spec = item.status, item.spec
        desired = max(check.minimum, int(spec.replicas or 1))
        ready = int(status.ready_replicas or 0)
        updated = int(status.updated_replicas or 0)
        available = int(status.available_replicas or 0)
        observed = int(status.observed_generation or 0) >= int(item.metadata.generation or 1)
        passed = observed and ready >= desired and updated >= desired and available >= check.minimum
        return passed, f"Deployment {check.name}: ready={ready}, updated={updated}, available={available}, desired={desired}, observed={observed}"
    if check.check_type == "deployment_pods_healthy":
        deployment = clients["apps"].read_namespaced_deployment(check.name, namespace)
        selector = deployment.spec.selector.match_labels or {}
        if not selector:
            return False, f"Deployment {check.name}: no pod label selector is configured"
        label_selector = ",".join(f"{key}={value}" for key, value in sorted(selector.items()))
        pods = clients["core"].list_namespaced_pod(namespace, label_selector=label_selector).items
        if not pods:
            return False, f"Deployment {check.name}: no matching pods found"
        unhealthy = []
        pod_names = {pod.metadata.name for pod in pods}
        for pod in pods:
            reasons = []
            pod_status = pod.status
            for container in ((pod_status.container_statuses or []) if pod_status else []):
                waiting = getattr(getattr(container, "state", None), "waiting", None)
                current_terminated = getattr(getattr(container, "state", None), "terminated", None)
                terminated = getattr(getattr(container, "last_state", None), "terminated", None)
                if waiting and waiting.reason:
                    reasons.append(waiting.reason)
                if current_terminated and current_terminated.reason:
                    reasons.append(current_terminated.reason)
                if terminated and terminated.reason == "OOMKilled":
                    reasons.append("OOMKilled")
            ready = bool(pod_status and any(condition.type == "Ready" and condition.status == "True"
                        for condition in (pod_status.conditions or [])))
            if not ready or reasons:
                unhealthy.append(f"{pod.metadata.name}=" + ("/".join(sorted(set(reasons))) or "NotReady"))
        event_notes = []
        events = clients["core"].list_namespaced_event(namespace).items
        for event in events:
            involved = getattr(event, "involved_object", None)
            reason = getattr(event, "reason", "") or ""
            if (involved and involved.name in pod_names and
                    reason in {"BackOff", "Failed", "FailedScheduling", "FailedMount", "FailedCreate"}):
                event_notes.append(f"{involved.name}:{reason}")
        ready_count = sum(1 for pod in pods if pod.status and any(
            condition.type == "Ready" and condition.status == "True"
            for condition in (pod.status.conditions or [])))
        passed = not unhealthy and ready_count >= check.minimum
        details = f"Deployment {check.name}: ready pods={ready_count}/{len(pods)}, required={check.minimum}"
        if unhealthy:
            details += "; unhealthy=" + ",".join(unhealthy[:8])
        if event_notes:
            details += "; events=" + ",".join(sorted(set(event_notes))[:8])
        return passed, details[:900]
    if check.check_type == "service_endpoints":
        clients["core"].read_namespaced_service(check.name, namespace)
        endpoints = clients["core"].read_namespaced_endpoints(check.name, namespace)
        ready = sum(len(subset.addresses or []) for subset in (endpoints.subsets or []))
        return ready >= check.minimum, f"Service {check.name}: ready endpoints={ready}, required={check.minimum}"
    if check.check_type == "service_load_balancer":
        service = clients["core"].read_namespaced_service(check.name, namespace)
        if service.spec.type != "LoadBalancer":
            return False, f"Service {check.name}: type={service.spec.type}, required=LoadBalancer"
        status = service.status.load_balancer if service.status else None
        ingress = status.ingress if status else []
        addresses = [entry.ip or entry.hostname for entry in (ingress or [])]
        addresses = [value for value in addresses if value]
        return bool(addresses), f"Service {check.name}: LoadBalancer address assigned={bool(addresses)}"
    if check.check_type == "job_complete":
        item = clients["batch"].read_namespaced_job(check.name, namespace)
        status = item.status
        succeeded = int(status.succeeded or 0)
        failed = int(status.failed or 0)
        complete = any(condition.type == "Complete" and condition.status == "True" for condition in (status.conditions or []))
        return complete and succeeded >= check.minimum, f"Job {check.name}: succeeded={succeeded}, failed={failed}, complete={complete}"
    if check.check_type == "ingress_ready":
        item = clients["networking"].read_namespaced_ingress(check.name, namespace)
        ingress = item.status.load_balancer.ingress if item.status and item.status.load_balancer else []
        addresses = [entry.ip or entry.hostname for entry in (ingress or [])]
        addresses = [value for value in addresses if value]
        return bool(addresses), f"Ingress {check.name}: load-balancer address assigned={bool(addresses)}"
    if check.check_type == "nodes_ready":
        nodes = clients["core"].list_node().items
        ready = sum(1 for node in nodes if not node.spec.unschedulable and any(
            condition.type == "Ready" and condition.status == "True"
            for condition in (node.status.conditions or [])))
        return ready >= check.minimum, f"Cluster nodes: ready and schedulable={ready}/{len(nodes)}, required={check.minimum}"
    raise ValueError("Unsupported Kubernetes check")
