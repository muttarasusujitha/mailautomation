"""Specialist for submitted Prometheus and Grafana evidence."""
from __future__ import annotations


class ObservabilityValidationAgent:
    """Validate configured monitoring artifacts without claiming runtime health."""

    SUPPORTED_CHECKS = {"prometheus_config", "grafana_dashboard"}

    @classmethod
    def evaluate(cls, check_type: str, content: bytes, expected: str = "") -> tuple[bool, str]:
        if check_type not in cls.SUPPORTED_CHECKS:
            return False, "Observability artifact agent does not support this check type"
        from app.tool_artifacts import validate_tool_artifact
        return validate_tool_artifact(check_type, content, expected)
