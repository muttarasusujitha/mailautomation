"""Read-only Prometheus evidence checks for a learner-scoped namespace."""
from __future__ import annotations

import http.client
import json
import os
import re
from typing import Any


class ObservabilityValidationAgent:
    """Check Prometheus targets or loaded alert rules without accepting URLs."""

    SERVICE_NAME = re.compile(r"^[a-z0-9](?:[-a-z0-9]*[a-z0-9]){0,61}$")
    MAX_RESPONSE_BYTES = 256 * 1024

    @classmethod
    def evaluate(cls, namespace: str, check: Any) -> tuple[bool, str]:
        if not cls.SERVICE_NAME.fullmatch(check.name):
            raise ValueError("Prometheus service name is invalid")
        if not cls.SERVICE_NAME.fullmatch(namespace):
            raise ValueError("Learner namespace is invalid")
        expected = check.expected_value.strip()
        if not expected or len(expected) > 120 or any(ord(char) < 33 for char in expected):
            raise ValueError("An exact Prometheus job or alert name is required")
        if check.check_type == "prometheus_targets_healthy":
            path = "/api/v1/targets?state=active"
        elif check.check_type == "prometheus_alert_rule_loaded":
            path = "/api/v1/rules?type=alert"
        else:
            raise ValueError("Unsupported observability check")
        cluster_domain = os.getenv("KUBERNETES_CLUSTER_DOMAIN", "cluster.local").strip().lower()
        domain_pattern = r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$"
        if not re.fullmatch(domain_pattern, cluster_domain):
            raise ValueError("Kubernetes cluster DNS domain is invalid")
        host = f"{check.name}.{namespace}.svc.{cluster_domain}"
        connection = http.client.HTTPConnection(host, 9090, timeout=4)
        try:
            connection.request("GET", path, headers={"Accept": "application/json", "Connection": "close"})
            response = connection.getresponse()
            raw = response.read(cls.MAX_RESPONSE_BYTES + 1)
            if response.status != 200:
                return False, f"Prometheus service {check.name}: HTTP {response.status} for fixed API check"
            if len(raw) > cls.MAX_RESPONSE_BYTES:
                return False, "Prometheus API response exceeded the evidence size limit"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                return False, "Prometheus API returned invalid JSON"
            if not isinstance(payload, dict) or payload.get("status") != "success":
                return False, "Prometheus API did not report a successful query"
            data = payload.get("data")
            if check.check_type == "prometheus_targets_healthy":
                active = data.get("activeTargets") if isinstance(data, dict) else None
                if not isinstance(active, list):
                    return False, "Prometheus response did not include activeTargets"
                matches = [target for target in active if isinstance(target, dict) and
                           isinstance(target.get("labels"), dict) and
                           target["labels"].get("job") == expected]
                healthy = [target for target in matches if target.get("health") == "up"]
                minimum = check.minimum
                passed = len(matches) >= minimum and len(healthy) == len(matches)
                return passed, (f"Prometheus job {expected}: healthy targets={len(healthy)}/{len(matches)}, "
                                f"required targets={minimum}; other active jobs excluded")
            groups = data.get("groups") if isinstance(data, dict) else None
            if not isinstance(groups, list):
                return False, "Prometheus response did not include alert-rule groups"
            alerts = [rule for group in groups if isinstance(group, dict)
                      for rule in (group.get("rules") or []) if isinstance(rule, dict)
                      and rule.get("type") == "alerting" and rule.get("name") == expected]
            passed = len(alerts) >= check.minimum
            states = sorted({str(rule.get("state") or "unknown") for rule in alerts})
            return passed, (f"Prometheus alert rule {expected}: loaded rules={len(alerts)}, "
                            f"required={check.minimum}, states={','.join(states) or 'not loaded'}")
        finally:
            connection.close()
