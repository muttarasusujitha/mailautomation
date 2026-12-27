"""Specialist for instructor-scoped security artifact checks."""
from __future__ import annotations


class SecurityValidationAgent:
    """Evaluate only configured security evidence from uploaded artifacts."""

    SUPPORTED_CHECKS = {
        "dockerfile_non_root", "yaml_path_equals", "json_path_equals", "file_not_contains",
    }

    @classmethod
    def evaluate(cls, check_type: str, content: bytes, expected: str = "") -> tuple[bool, str]:
        if check_type not in cls.SUPPORTED_CHECKS:
            return False, "Security artifact agent does not support this check type"
        if check_type == "file_not_contains":
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError:
                return False, "Security artifact is not UTF-8 text"
            passed = expected not in text
            return passed, "Configured forbidden text was absent" if passed else "Configured forbidden text was present"
        from app.tool_artifacts import validate_tool_artifact
        return validate_tool_artifact(check_type, content, expected)
