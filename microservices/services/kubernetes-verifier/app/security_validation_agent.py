"""Deterministic security checks over learner-scoped Kubernetes resources."""
from __future__ import annotations

from typing import Any


class SecurityValidationAgent:
    """Evaluate explicit pod and network isolation properties from live API data."""

    @staticmethod
    def deployment_pod_security(deployment: Any) -> tuple[bool, str]:
        pod_spec = deployment.spec.template.spec
        containers = pod_spec.containers or []
        if not containers:
            return False, "Deployment has no containers"
        problems = []
        pod_context = pod_spec.security_context
        if not pod_context or pod_context.run_as_non_root is not True:
            problems.append("pod runAsNonRoot is not true")
        for container in containers:
            context = container.security_context
            label = container.name or "unnamed"
            if not context:
                problems.append(f"{label}: securityContext missing")
                continue
            if context.privileged is True:
                problems.append(f"{label}: privileged=true")
            if context.allow_privilege_escalation is not False:
                problems.append(f"{label}: allowPrivilegeEscalation is not false")
            if context.read_only_root_filesystem is not True:
                problems.append(f"{label}: readOnlyRootFilesystem is not true")
            capabilities = context.capabilities
            dropped = {str(item).upper() for item in ((capabilities.drop or []) if capabilities else [])}
            if "ALL" not in dropped:
                problems.append(f"{label}: capabilities.drop does not include ALL")
        return not problems, "; ".join(problems[:8]) if problems else "Restricted pod and container security context is present"

    @staticmethod
    def network_policy_present(policy: Any) -> tuple[bool, str]:
        spec = policy.spec
        ingress = spec.ingress or []
        egress = spec.egress or []
        policy_types = set(spec.policy_types or [])
        selector = spec.pod_selector
        has_rules = bool(ingress or egress)
        isolates_ingress = "Ingress" in policy_types
        isolates_egress = "Egress" in policy_types
        passed = bool(selector is not None and has_rules and (isolates_egress or isolates_ingress))
        evidence = (f"NetworkPolicy {policy.metadata.name}: ingress_rules={len(ingress)}, "
                    f"egress_rules={len(egress)}, policy_types={','.join(sorted(policy_types)) or 'none'}, "
                    f"pod_selector={'present' if selector is not None else 'missing'}")
        return passed, evidence

    @staticmethod
    def service_account_token_disabled(deployment: Any) -> tuple[bool, str]:
        pod_spec = deployment.spec.template.spec
        disabled = pod_spec.automount_service_account_token is False
        account = pod_spec.service_account_name or "default"
        return disabled, (f"Deployment {deployment.metadata.name}: serviceAccount={account}, "
                          f"automountServiceAccountToken={pod_spec.automount_service_account_token!r}")
