"""Deterministic specialist for instructor-scoped HTTPS exposure checks."""
from __future__ import annotations


class DeploymentExposureAgent:
    """Check an approved HTTPS endpoint and report only observed evidence."""

    @staticmethod
    def port_parameter(check: dict, submitted_port: int) -> int:
        """Require the assessed port to match both instructor and learner inputs."""
        expected_port = check.get("port", 443)
        if isinstance(expected_port, bool) or not isinstance(expected_port, int) or not 1 <= expected_port <= 65535:
            raise ValueError("Instructor expected port must be an integer from 1 to 65535")
        if expected_port != submitted_port:
            raise ValueError("Submitted HTTPS URL port does not match the instructor parameter")
        return expected_port

    @staticmethod
    def response_matches(check: dict, status: int, body: str) -> bool:
        """Compare observed HTTP evidence with the saved instructor expectations."""
        expected_status = check.get("expected_status")
        body_match = check.get("expected_body_contains", "")
        return (isinstance(expected_status, int) and not isinstance(expected_status, bool) and
                status == expected_status and isinstance(body_match, str) and body_match in body)
