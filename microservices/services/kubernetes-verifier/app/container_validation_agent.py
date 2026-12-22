"""Deterministic specialist for exact live container parameter checks."""
from __future__ import annotations


ALLOWED_PARAMETERS = {"image", "container_port", "requests.cpu", "limits.cpu", "requests.memory", "limits.memory"}


class ContainerValidationAgent:
    """Compare only explicitly supplied parameters with learner-scoped live state."""

    @staticmethod
    def compare_parameters(expected: dict[str, str], observed: dict[str, object]) -> list[str]:
        """Return parameter mismatches; never infer omitted instructor requirements."""
        mismatches = []
        for key, wanted in expected.items():
            actual = observed.get(key, "")
            if key == "container_port" and isinstance(actual, set):
                matched = wanted in actual
            else:
                matched = actual == wanted
            if not matched:
                display = ",".join(sorted(actual)) if isinstance(actual, set) else str(actual or "missing")
                mismatches.append(f"{key}: observed={display}, expected={wanted}")
        return mismatches
