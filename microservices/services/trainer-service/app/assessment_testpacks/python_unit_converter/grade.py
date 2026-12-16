"""Deterministic grader for the Python unit-converter assessment pack v1."""
from pathlib import Path
import subprocess
import sys


ENTRYPOINT = "converter.py"


def _run(project_dir, input_text):
    program = Path(project_dir) / ENTRYPOINT
    if not program.is_file():
        return None, "Required file converter.py is missing"
    try:
        result = subprocess.run(
            [sys.executable, str(program)], input=input_text, text=True,
            capture_output=True, timeout=1, cwd=project_dir, check=False,
        )
        return result, ""
    except subprocess.TimeoutExpired:
        return None, "Program exceeded the 1 second check limit"
    except Exception as exc:
        return None, f"Could not run submission: {type(exc).__name__}"


def _row(case_id, passed, message):
    return {"case_id": case_id, "passed": bool(passed), "message": message[:200]}


def _exact_output(project_dir, case_id, input_text, expected):
    result, error = _run(project_dir, input_text)
    if result is None:
        return _row(case_id, False, error)
    actual = result.stdout.strip()
    passed = result.returncode == 0 and actual == expected
    return _row(case_id, passed, "Expected output matched" if passed else f"Expected {expected!r}; got {actual[:120]!r}")


def _invalid_input(project_dir, case_id, input_text):
    result, error = _run(project_dir, input_text)
    if result is None:
        return _row(case_id, False, error)
    has_error = bool(result.stderr.strip() or result.stdout.strip())
    no_traceback = "Traceback" not in result.stderr
    passed = result.returncode != 0 and has_error and no_traceback
    return _row(case_id, passed, "Invalid input handled without traceback" if passed else "Expected non-zero exit and a concise error without traceback")


def grade(project_dir):
    """Run independent behavioral checks and return one result per rubric row."""
    return [
        _exact_output(project_dir, "case-1", "10 km\n", "6.21 mi"),
        _exact_output(project_dir, "case-2", "2.5 kg\n", "5.51 lb"),
        _exact_output(project_dir, "case-3", "10 mi\n", "16.09 km"),
        _exact_output(project_dir, "case-4", "5 lb\n", "2.27 kg"),
        _exact_output(project_dir, "case-5", "0 km\n", "0.00 mi"),
        _invalid_input(project_dir, "case-6", "ten km\n"),
        _invalid_input(project_dir, "case-7", "10 m\n"),
    ]
