"""Isolated DevOps assessment executor.

Deploy this service only on a dedicated runner host. It requires a local Docker
daemon with the runsc (gVisor) runtime registered and pinned runtime images.
Never place this service or its Docker socket on the production app host.
"""
import base64
import hmac
import http.client
import ipaddress
import io
import json
import math
import os
import re
import socket
import ssl
import tarfile
import threading
import time
import uuid
from typing import Any
from urllib.parse import urlsplit

import docker
from docker.errors import DockerException, ImageNotFound, NotFound
from docker.types import LogConfig
from fastapi import FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import JSONResponse
from app.kubernetes_manifests import validate_kubernetes_manifest
from app.tool_artifacts import SUPPORTED_TOOL_CHECKS, validate_tool_artifact
from app.deployment_exposure_agent import DeploymentExposureAgent
from app.security_validation_agent import SecurityValidationAgent
from app.observability_validation_agent import ObservabilityValidationAgent

app = FastAPI(title="TrainerSync assessment runner", docs_url=None, redoc_url=None)
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
MAX_EXTRACTED_BYTES = 8 * 1024 * 1024
MAX_FILES = 100
MAX_TESTS = 20
MAX_CASE_TIMEOUT_SECONDS = 8
MAX_TOTAL_RUNTIME_SECONDS = 30
MAX_OUTPUT_BYTES = 8192
MAX_GRADER_SCRIPT_BYTES = 64 * 1024
SAFE_PATH = re.compile(r"^[A-Za-z0-9_./-]{1,180}$")
DEVOPS_PROJECT_SUFFIXES = {
    ".yaml", ".yml", ".json", ".tf", ".tfvars", ".hcl", ".sh", ".bash",
    ".md", ".txt", ".toml", ".ini", ".conf", ".properties", ".xml", ".html",
    ".css", ".py", ".js", ".ts", ".go", ".java", ".sql", ".log",
    ".png", ".jpg", ".jpeg", ".webp",
}
DEVOPS_PROJECT_FILENAMES = {"dockerfile", ".dockerignore", "makefile"}
try:
    RUNNER_CONCURRENCY = max(1, min(int(os.getenv("ASSESSMENT_RUNNER_CONCURRENCY", "2")), 8))
except ValueError:
    RUNNER_CONCURRENCY = 2
RUNNER_SLOTS = threading.BoundedSemaphore(value=RUNNER_CONCURRENCY)
ALLOWED_SUFFIXES = {
    "python": {".py", ".json", ".yaml", ".yml", ".txt", ".ini", ".toml", ".csv", ".tsv", ".md", ".xml", ".html", ".css", ".sql"},
    "bash": {".sh", ".json", ".yaml", ".yml", ".txt", ".conf", ".ini", ".csv", ".tsv", ".md", ".xml", ".sql"},
    "javascript": {".js", ".mjs", ".cjs", ".json", ".txt", ".csv", ".md", ".html", ".css", ".yaml", ".yml"},
    "typescript": {".ts", ".json", ".txt", ".csv", ".md", ".html", ".css", ".yaml", ".yml"},
    "java": {".java", ".txt", ".properties", ".json", ".csv", ".md", ".xml", ".yaml", ".yml"},
    "go": {".go", ".txt", ".mod", ".sum", ".json", ".csv", ".md", ".yaml", ".yml"},
    "c": {".c", ".h", ".txt", ".csv", ".md"},
    "cpp": {".cc", ".cpp", ".cxx", ".h", ".hpp", ".txt", ".csv", ".md"},
    "rust": {".rs", ".toml", ".txt", ".json", ".csv", ".md", ".yaml", ".yml"},
}
IMAGE_ENV = {
    "python": "ASSESSMENT_RUNNER_PYTHON_IMAGE", "bash": "ASSESSMENT_RUNNER_BASH_IMAGE",
    "javascript": "ASSESSMENT_RUNNER_NODE_IMAGE", "typescript": "ASSESSMENT_RUNNER_TYPESCRIPT_IMAGE",
    "java": "ASSESSMENT_RUNNER_JAVA_IMAGE", "go": "ASSESSMENT_RUNNER_GO_IMAGE",
    "c": "ASSESSMENT_RUNNER_C_IMAGE", "cpp": "ASSESSMENT_RUNNER_CPP_IMAGE",
    "rust": "ASSESSMENT_RUNNER_RUST_IMAGE",
}


def _settings():
    return {
        "token": os.getenv("ASSESSMENT_RUNNER_TOKEN", ""),
        "runtime": os.getenv("ASSESSMENT_SANDBOX_RUNTIME", ""),
        "images": {language: os.getenv(env_name, "") for language, env_name in IMAGE_ENV.items()},
    }


def _client():
    try:
        return docker.from_env(timeout=5)
    except DockerException as exc:
        raise HTTPException(503, "Sandbox daemon is unavailable") from exc


def _ready(language=None, client=None):
    settings = _settings()
    if not settings["token"] or len(settings["token"]) < 32:
        return False, "runner token is missing or too short"
    if settings["runtime"] != "runsc":
        return False, "gVisor runsc runtime is required"
    try:
        client = client or _client()
        runtimes = (client.info().get("Runtimes") or {})
        if "runsc" not in runtimes:
            return False, "Docker daemon does not have runsc registered"
        languages = [language] if language else list(ALLOWED_SUFFIXES)
        ready_images = []
        for item in languages:
            image = settings["images"].get(item, "")
            if not image or "@sha256:" not in image:
                continue
            try:
                client.images.get(image)
                ready_images.append(item)
            except ImageNotFound:
                continue
        if not ready_images:
            return False, f"No pinned, preloaded runtime image is ready for {language}" if language else "No pinned runtime images are preloaded"
    except (DockerException, HTTPException):
        return False, "sandbox runtime or pinned image is unavailable"
    return True, "ready"


@app.get("/health")
def health(language: str = Query(default=""), project_type: str = Query(default="")):
    if project_type == "devops_project":
        token_ready = bool(_settings()["token"] and len(_settings()["token"]) >= 32)
        return JSONResponse({"status": "ready" if token_ready else "blocked",
                             "sandbox": "static artifact checker ready" if token_ready else "runner token is missing or too short",
                             "project_types": ["devops_project"]}, status_code=200 if token_ready else 503)
    if language and language not in ALLOWED_SUFFIXES:
        raise HTTPException(400, "Unsupported coding runtime")
    ready, detail = _ready(language or None)
    return JSONResponse({"status": "ready" if ready else "blocked", "sandbox": detail,
                         "runtimes": sorted(ALLOWED_SUFFIXES)},
                        status_code=200 if ready else 503)


def _validate_spec(spec: dict[str, Any]):
    if not isinstance(spec, dict) or spec.get("language") not in ALLOWED_SUFFIXES:
        raise HTTPException(400, "Unsupported coding runtime")
    project_type = str(spec.get("project_type") or "code")
    if project_type not in {"code", "devops_project"}:
        raise HTTPException(400, "Unsupported assessment project type")
    if project_type == "devops_project" and spec["language"] != "python":
        raise HTTPException(400, "DevOps project checks require the isolated Python grader runtime")
    entrypoint = str(spec.get("entrypoint") or "")
    if project_type == "devops_project":
        if entrypoint and (not SAFE_PATH.fullmatch(entrypoint) or entrypoint.startswith("/") or ".." in entrypoint.split("/")):
            raise HTTPException(400, "Primary artifact must be a safe relative file path")
    else:
        if not SAFE_PATH.fullmatch(entrypoint) or entrypoint.startswith("/") or ".." in entrypoint.split("/"):
            raise HTTPException(400, "Entry point must be a safe relative file path")
        if os.path.splitext(entrypoint)[1].lower() not in ALLOWED_SUFFIXES[spec["language"]]:
            raise HTTPException(400, "Entry point extension does not match its runtime")
    grading_mode = str(spec.get("grading_mode") or "stdin_stdout")
    if project_type == "devops_project" and grading_mode == "devops_checks":
        cases = spec.get("test_cases")
        if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_TESTS:
            raise HTTPException(400, f"Provide between 1 and {MAX_TESTS} DevOps artifact checks")
        clean, total_points = [], 0.0
        valid_evidence_gates = {"microservices", "artifacts", "security_artifacts", "observability_artifacts", "security", "observability", "reliability", "reproducibility"}
        gate_check_types = {
            "microservices": {"microservices_compose"},
            "artifacts": None,
            "security_artifacts": {"dockerfile_non_root", "yaml_path_equals", "json_path_equals", "file_not_contains"},
            "observability_artifacts": {"prometheus_config", "grafana_dashboard"},
            "security": set(),
            "observability": set(),
            "reliability": set(),
            "reproducibility": {"docker_compose", "terraform_plan_json", "cloudformation_template", "ansible_playbook", "yaml_valid"},
        }
        for index, case in enumerate(cases, 1):
            if not isinstance(case, dict):
                raise HTTPException(400, "Every DevOps artifact check must be an object")
            case_id = str(case.get("case_id") or f"case-{index}")[:80]
            title = str(case.get("title") or f"Artifact check {index}")[:120]
            check_type = str(case.get("check_type") or "")
            gate = str(case.get("gate") or "artifacts")
            path = str(case.get("path") or "")
            expected = str(case.get("expected") or "")
            try:
                points = float(case.get("points"))
            except (TypeError, ValueError):
                raise HTTPException(400, "DevOps artifact check points must be numeric")
            if check_type not in {"file_exists", "file_contains", "file_not_contains", "kubernetes_manifest"} | SUPPORTED_TOOL_CHECKS:
                raise HTTPException(400, "Unsupported DevOps artifact check type")
            if gate not in valid_evidence_gates or (gate_check_types[gate] is not None and check_type not in gate_check_types[gate]):
                raise HTTPException(400, f"Check type {check_type} cannot provide supported {gate} evidence")
            if not SAFE_PATH.fullmatch(path) or path.startswith("/") or ".." in path.split("/"):
                raise HTTPException(400, "DevOps check path must be a safe relative path")
            if check_type in {"file_contains", "file_not_contains", "json_path_equals", "yaml_path_equals"} and (not expected.strip() or len(expected.encode("utf-8")) > 2000):
                raise HTTPException(400, "Text checks need an expected string no larger than 2 KB")
            if check_type == "kubernetes_manifest" and len(expected) > 500:
                raise HTTPException(400, "Expected Kubernetes kinds are limited to 500 characters")
            if not math.isfinite(points) or points <= 0 or points > 100:
                raise HTTPException(400, "Each DevOps artifact check needs 0–100 points")
            if any(row["case_id"] == case_id for row in clean):
                raise HTTPException(400, "DevOps check IDs must be unique")
            total_points += points
            clean.append({"case_id": case_id, "title": title, "points": points,
                          "check_type": check_type, "path": path, "expected": expected, "gate": gate})
        if total_points > 1000:
            raise HTTPException(400, "DevOps assessment total cannot exceed 1000 points")
        return {"language": "python", "entrypoint": entrypoint, "project_type": project_type,
                "grading_mode": grading_mode, "test_cases": clean}
    if grading_mode == "python_script":
        script = spec.get("grader_script")
        if spec["language"] != "python":
            raise HTTPException(400, "Uploaded grader scripts require the Python runtime")
        if not isinstance(script, str) or not script.strip() or len(script.encode("utf-8")) > MAX_GRADER_SCRIPT_BYTES:
            raise HTTPException(400, "Python grader script must contain 1 to 65536 bytes")
        cases = spec.get("test_cases")
        if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_TESTS:
            raise HTTPException(400, f"Provide between 1 and {MAX_TESTS} Python script checks")
        clean, total_points = [], 0.0
        for index, case in enumerate(cases, 1):
            if not isinstance(case, dict):
                raise HTTPException(400, "Every Python script check must be an object")
            try:
                points = float(case.get("points"))
            except (TypeError, ValueError):
                raise HTTPException(400, "Python script check points must be numeric")
            case_id = str(case.get("case_id") or f"case-{index}")[:80]
            title = str(case.get("title") or f"Check {index}")[:120]
            gate = str(case.get("gate") or "code")
            if gate != "code":
                raise HTTPException(400, "Python project grader checks must use the code evidence gate")
            if not math.isfinite(points) or points <= 0 or points > 100:
                raise HTTPException(400, "Python script check points must be between 0 and 100")
            if any(item["case_id"] == case_id for item in clean):
                raise HTTPException(400, "Python script check IDs must be unique")
            total_points += points
            clean.append({"case_id": case_id, "title": title, "points": points, "gate": gate})
        if total_points > 1000:
            raise HTTPException(400, "Coding assessment total cannot exceed 1000 points")
        return {"language": "python", "entrypoint": entrypoint, "project_type": project_type, "grading_mode": grading_mode,
                "grader_script": script, "test_cases": clean}
    if project_type == "devops_project":
        raise HTTPException(400, "DevOps projects require instructor-authored Python project checks")
    if grading_mode != "stdin_stdout":
        raise HTTPException(400, "Unsupported coding grading mode")
    cases = spec.get("test_cases")
    if not isinstance(cases, list) or not 1 <= len(cases) <= MAX_TESTS:
        raise HTTPException(400, f"Provide between 1 and {MAX_TESTS} test cases")
    clean, total_seconds, total_points = [], 0, 0
    for index, case in enumerate(cases):
        if not isinstance(case, dict):
            raise HTTPException(400, "Every test case must be an object")
        try:
            points = float(case.get("points"))
            expected_exit = int(case.get("expected_exit_code", 0))
            timeout = int(case.get("timeout_seconds", 3))
        except (TypeError, ValueError):
            raise HTTPException(400, "Test points, exit code, and timeout must be numeric")
        stdin = str(case.get("stdin", ""))
        expected_stdout = str(case.get("expected_stdout", ""))
        title = str(case.get("title") or f"Check {index + 1}")[:120]
        if not math.isfinite(points) or points <= 0 or points > 100 or expected_exit < 0 or expected_exit > 255:
            raise HTTPException(400, "Test points or expected exit code are out of range")
        if not 1 <= timeout <= MAX_CASE_TIMEOUT_SECONDS:
            raise HTTPException(400, f"Test timeout must be 1 to {MAX_CASE_TIMEOUT_SECONDS} seconds")
        if len(stdin.encode()) > 16000 or len(expected_stdout.encode()) > 16000:
            raise HTTPException(413, "Test input or expected output is too large")
        if not expected_stdout.strip() and expected_exit == 0:
            raise HTTPException(400, "Every automatic check must assert expected output or a non-zero exit code")
        total_seconds += timeout
        total_points += points
        gate = str(case.get("gate") or "code")
        if gate != "code":
            raise HTTPException(400, "Coding test cases must use the code evidence gate")
        clean.append({"case_id": str(case.get("case_id") or index + 1)[:80], "title": title,
                      "points": points, "expected_exit_code": expected_exit,
                      "stdin": stdin, "expected_stdout": expected_stdout, "timeout_seconds": timeout,
                      "ignore_trailing_whitespace": bool(case.get("ignore_trailing_whitespace", True)), "gate": gate})
    if total_seconds > MAX_TOTAL_RUNTIME_SECONDS:
        raise HTTPException(400, "Combined test-case timeout exceeds the assessment runtime limit")
    if total_points > 1000:
        raise HTTPException(400, "Coding assessment total cannot exceed 1000 points")
    return {"language": spec["language"], "entrypoint": entrypoint, "project_type": project_type, "grading_mode": grading_mode,
            "test_cases": clean}


def _run_python_script_grader(client, image, runtime, files, spec, job_id):
    expected_cases = spec["test_cases"]
    case_ids_json = json.dumps([case["case_id"] for case in expected_cases])
    bootstrap = f'''import contextlib, importlib.util, io, json, sys
expected = {case_ids_json}
try:
    sys.path.insert(0, "/workspace")
    loader = importlib.util.spec_from_file_location("ts_custom_grader", "/grader/grade.py")
    module = importlib.util.module_from_spec(loader)
    loader.loader.exec_module(module)
    grade = getattr(module, "grade", None)
    if not callable(grade):
        raise ValueError("grader must define grade(project_dir)")
    with contextlib.redirect_stdout(io.StringIO()):
        results = grade("/workspace")
    if not isinstance(results, list) or len(results) != len(expected):
        raise ValueError("grader must return exactly one result per configured check")
    rows = {{}}
    for item in results:
        if not isinstance(item, dict) or not isinstance(item.get("case_id"), str) or not isinstance(item.get("passed"), bool):
            raise ValueError("each grader result needs case_id and a boolean passed value")
        case_id = item["case_id"]
        if case_id not in expected or case_id in rows:
            raise ValueError("grader returned an unknown or duplicate case_id")
        rows[case_id] = {{"case_id": case_id, "status": "passed" if item["passed"] else "failed",
                         "message": str(item.get("message") or "")[:1000]}}
    if set(rows) != set(expected):
        raise ValueError("grader omitted a configured check")
    print("__TRAINERSYNC_GRADE_RESULT__=" + json.dumps([rows[key] for key in expected]))
except Exception as exc:
    print("grader error: " + type(exc).__name__ + ": " + str(exc)[:500], file=sys.stderr)
    sys.exit(2)
'''
    container = None
    started = time.monotonic()
    try:
        container = client.containers.create(
            image=image, command=["python3", "/grader/runner.py"],
            environment={"PYTHONDONTWRITEBYTECODE": "1"}, user="65534:65534",
            working_dir="/workspace", runtime=runtime, network_mode="none", read_only=True,
            cap_drop=["ALL"], security_opt=["no-new-privileges:true"], pids_limit=32,
            mem_limit="128m", nano_cpus=500_000_000,
            tmpfs={"/workspace": "rw,nosuid,nodev,noexec,size=16m", "/tmp": "rw,nosuid,nodev,size=64m",
                   "/grader": "rw,nosuid,nodev,noexec,size=1m,uid=0,gid=0,mode=0755"},
            log_config=LogConfig(type="json-file", config={"max-size": "64k", "max-file": "1"}),
            labels={"trainersync.assessment-job": job_id}, detach=True)
        if not container.put_archive("/workspace", _tar_payload(files)):
            raise RuntimeError("Could not stage submission files")
        grader_files = {"grade.py": spec["grader_script"].encode("utf-8"), "runner.py": bootstrap.encode("utf-8")}
        if not container.put_archive("/grader", _tar_payload(grader_files, uid=0, gid=0)):
            raise RuntimeError("Could not stage the assessment grader")
        container.start()
        try:
            waited = container.wait(timeout=8)
        except Exception as exc:
            try:
                container.reload()
            except DockerException as daemon_exc:
                raise RuntimeError("Sandbox daemon stopped responding") from daemon_exc
            if container.status != "running":
                raise RuntimeError("Sandbox daemon failed while collecting the result") from exc
            try:
                container.kill()
            except DockerException as daemon_exc:
                raise RuntimeError("Could not stop an over-time sandbox") from daemon_exc
            return [{"case_id": case["case_id"], "title": case["title"], "gate": case.get("gate", "code"), "points": case["points"],
                     "awarded": 0, "status": "timeout", "exit_code": None, "stdout": "",
                     "stderr": "Grader exceeded the 8 second limit",
                     "duration_ms": int((time.monotonic() - started) * 1000)} for case in expected_cases]
        raw_stdout = container.logs(stdout=True, stderr=False)
        stdout = raw_stdout[-MAX_OUTPUT_BYTES:].decode("utf-8", errors="replace")
        stderr = _trim_output(container.logs(stdout=False, stderr=True))
        if int(waited.get("StatusCode", 255)) != 0:
            raise RuntimeError("Assessment script failed; submission was not scored")
        marker = "__TRAINERSYNC_GRADE_RESULT__="
        payload = next((line[len(marker):] for line in reversed(stdout.splitlines()) if line.startswith(marker)), None)
        if payload is None:
            raise RuntimeError("Assessment script returned no valid result")
        rows = json.loads(payload)
        if not isinstance(rows, list) or len(rows) != len(expected_cases):
            raise RuntimeError("Assessment script returned an invalid result set")
        by_id = {str(row.get("case_id")): row for row in rows if isinstance(row, dict)}
        if len(by_id) != len(expected_cases) or set(by_id) != {case["case_id"] for case in expected_cases}:
            raise RuntimeError("Assessment script results did not match configured checks")
        results = []
        for case in expected_cases:
            row = by_id[case["case_id"]]
            status = row.get("status")
            if status not in {"passed", "failed"}:
                raise RuntimeError("Assessment script returned an invalid check status")
            message = str(row.get("message") or "")[:1000]
            passed = status == "passed"
            results.append({"case_id": case["case_id"], "title": case["title"], "gate": case.get("gate", "code"), "points": case["points"],
                "awarded": case["points"] if passed else 0, "status": status,
                "exit_code": 0 if passed else 1, "stdout": message, "stderr": "",
                "duration_ms": int((time.monotonic() - started) * 1000)})
        return results
    except (DockerException, NotFound, RuntimeError, ValueError, TypeError) as exc:
        raise RuntimeError("Python assessment script failed") from exc
    finally:
        if container:
            try:
                container.remove(force=True)
            except Exception:
                pass


def _run_devops_artifact_checks(files: dict[str, bytes], cases: list[dict[str, Any]]):
    results = []
    for case in cases:
        content = files.get(case["path"])
        passed, message = False, "Required artifact was not found in the submitted ZIP"
        if content is not None:
            if case["check_type"] == "file_exists":
                passed, message = True, "Artifact is present"
            elif case["check_type"] == "kubernetes_manifest":
                passed, message = validate_kubernetes_manifest(content, case.get("expected", ""))
            elif case.get("gate") == "security_artifacts":
                passed, message = SecurityValidationAgent.evaluate(case["check_type"], content, case.get("expected", ""))
            elif case.get("gate") == "observability_artifacts":
                passed, message = ObservabilityValidationAgent.evaluate(case["check_type"], content, case.get("expected", ""))
            elif case["check_type"] in SUPPORTED_TOOL_CHECKS:
                passed, message = validate_tool_artifact(case["check_type"], content, case.get("expected", ""))
            else:
                try:
                    text = content.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = None
                if text is None:
                    message = "Artifact is not UTF-8 text and cannot be checked as a text file"
                elif case["check_type"] == "file_contains":
                    passed = case["expected"] in text
                    message = "Expected text was found" if passed else "Expected text was not found"
                else:
                    passed = case["expected"] not in text
                    message = "Forbidden text was absent" if passed else "Forbidden text was found"
        results.append({"case_id": case["case_id"], "title": case["title"], "gate": case.get("gate", "artifacts"), "points": case["points"],
                        "awarded": case["points"] if passed else 0, "status": "passed" if passed else "failed",
                        "exit_code": 0 if passed else 1, "stdout": message, "stderr": "", "duration_ms": 0})
    return results


def _validate_public_https_origin(value: str):
    if not isinstance(value, str) or len(value) > 300:
        raise ValueError("Application URL is invalid")
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or
            parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
        raise ValueError("Use a public HTTPS origin without credentials, path, query or fragment")
    port = parsed.port
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("HTTPS port must be between 1 and 65535")
    try:
        host = parsed.hostname.rstrip(".").encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise ValueError("Application hostname is invalid") from exc
    if not host or any(ord(char) < 33 for char in host):
        raise ValueError("Application hostname is invalid")
    return host, port


def _resolve_public_application_host(host: str, port: int) -> str:
    try:
        addresses = sorted({row[4][0] for row in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)})
    except OSError as exc:
        raise ValueError("Application hostname did not resolve") from exc
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("Application URL resolves to a private or non-public address")
    return addresses[0]


def _run_public_https_checks(origin: str, checks: list[dict[str, Any]]):
    host, origin_port = _validate_public_https_origin(origin)
    results = []
    context = ssl.create_default_context()
    for check in checks:
        started = time.monotonic()
        sock = None
        try:
            path = check["path"]
            port = DeploymentExposureAgent.port_parameter(check, origin_port or check.get("port", 443))
            address = _resolve_public_application_host(host, port)
            body = json.dumps(check.get("request_json"), separators=(",", ":")).encode("utf-8") if "request_json" in check else b""
            sock = socket.create_connection((address, port), timeout=5)
            sock.settimeout(5)
            tls = context.wrap_socket(sock, server_hostname=host)
            sock = tls
            host_header = f"[{host}]" if ":" in host else host
            if port != 443:
                host_header = f"{host_header}:{port}"
            request_headers = [f"{check['method']} {path} HTTP/1.1", f"Host: {host_header}",
                "User-Agent: TrainerSync-Capstone-Verifier/1.0", "Accept: application/json, text/plain, */*",
                "Accept-Encoding: identity", "Connection: close"]
            if body:
                request_headers.extend(["Content-Type: application/json", f"Content-Length: {len(body)}"])
            tls.sendall(("\r\n".join(request_headers) + "\r\n\r\n").encode("ascii") + body)
            response = http.client.HTTPResponse(tls)
            response.begin()
            status = int(response.status)
            content = response.read(65537)
            if len(content) > 65536:
                content = content[:65536]
            text = content.decode("utf-8", errors="replace")
            passed = DeploymentExposureAgent.response_matches(check, status, text)
            results.append({"check_id": check["id"], "title": check["title"],
                "gate": check["gate"], "status": "passed" if passed else "failed",
                "http_status": status, "expected_status": check["expected_status"],
                "evidence": f"HTTPS port {port} {check['method']} {path} returned HTTP {status}; body-match={check.get('expected_body_contains', '') in text}",
                "duration_ms": int((time.monotonic() - started) * 1000)})
        except Exception as exc:
            results.append({"check_id": check["id"], "title": check["title"], "gate": check["gate"],
                "status": "error", "evidence": f"HTTPS check failed: {type(exc).__name__}",
                "duration_ms": int((time.monotonic() - started) * 1000)})
        finally:
            if sock:
                try:
                    sock.close()
                except OSError:
                    pass
    return results


def _archive_submission(filename: str, raw: bytes, language: str, project_type: str = "code"):
    suffixes = ALLOWED_SUFFIXES[language]
    files: dict[str, bytes] = {}
    total = 0
    if filename.lower().endswith(".zip"):
        try:
            with zipfile_open(raw) as archive:
                members = [entry for entry in archive.getmembers() if entry.isfile()]
                if len(members) > MAX_FILES:
                    raise HTTPException(413, "Submission archive contains too many files")
                for member in members:
                    name = member.name.replace("\\", "/")
                    if (not SAFE_PATH.fullmatch(name) or name.startswith("/") or
                            ".." in name.split("/") or member.issym() or member.islnk()):
                        raise HTTPException(400, "Submission archive contains an unsafe path")
                    total += member.size
                    if total > MAX_EXTRACTED_BYTES:
                        raise HTTPException(413, "Extracted submission exceeds 8 MB")
                    member_name = name.rsplit("/", 1)[-1].lower()
                    supported = (os.path.splitext(member_name)[1].lower() in DEVOPS_PROJECT_SUFFIXES or
                                 member_name in DEVOPS_PROJECT_FILENAMES or member_name.startswith("dockerfile.")) if project_type == "devops_project" else os.path.splitext(name)[1].lower() in suffixes
                    if not supported:
                        continue
                    stream = archive.extractfile(member)
                    if stream:
                        files[name] = stream.read(MAX_EXTRACTED_BYTES + 1)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(400, "Submission ZIP could not be read") from exc
    else:
        if project_type == "devops_project":
            raise HTTPException(415, "DevOps project submissions must be a ZIP containing project files and evidence")
        name = os.path.basename(filename.replace("\\", "/"))
        if not SAFE_PATH.fullmatch(name) or os.path.splitext(name)[1].lower() not in suffixes:
            raise HTTPException(415, "Upload a ZIP or one source file matching the selected runtime")
        if len(raw) > MAX_EXTRACTED_BYTES:
            raise HTTPException(413, "Source file is limited to 8 MB")
        files[name] = raw
    if not files or len(files) > MAX_FILES:
        raise HTTPException(400, "Submission contains no supported source files")
    return files


def zipfile_open(raw):
    import zipfile
    return zipfile.ZipFile(io.BytesIO(raw))


def _tar_payload(files: dict[str, bytes], uid: int = 65534, gid: int = 65534):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o444
            info.uid, info.gid = uid, gid
            archive.addfile(info, io.BytesIO(content))
    return stream.getvalue()


def _trim_output(value: bytes):
    value = value[:MAX_OUTPUT_BYTES]
    return value.decode("utf-8", errors="replace")


def _run_one(client, image, runtime, language, entrypoint, files, case, job_id):
    source = f"/workspace/{entrypoint}"
    stem = os.path.splitext(os.path.basename(entrypoint))[0]
    commands = {
        "python": f"python3 {source}", "bash": f"bash {source}",
        "javascript": f"node {source}", "typescript": f"tsc --target ES2022 --module commonjs --outDir /tmp {source} && node /tmp/{stem}.js",
        "java": f"javac -d /tmp {source} && java -cp /tmp {stem}",
        "go": f"GOTOOLCHAIN=local GOPROXY=off GOCACHE=/tmp/go-cache go run {source}",
        "c": f"gcc -O2 {source} -o /tmp/ts-submission && /tmp/ts-submission",
        "cpp": f"g++ -std=c++17 -O2 {source} -o /tmp/ts-submission && /tmp/ts-submission",
        "rust": f"rustc -O {source} -o /tmp/ts-submission && /tmp/ts-submission",
    }
    command = commands[language]
    encoded_stdin = base64.b64encode(case["stdin"].encode()).decode("ascii")
    shell_command = "printf %s \"$TS_TEST_INPUT_B64\" | base64 -d | " + command
    container = None
    started = time.monotonic()
    try:
        container = client.containers.create(
            image=image,
            command=["/bin/sh", "-lc", shell_command],
            environment={"TS_TEST_INPUT_B64": encoded_stdin, "PYTHONDONTWRITEBYTECODE": "1"},
            user="65534:65534", working_dir="/workspace", runtime=runtime,
            network_mode="none", read_only=True, cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"], pids_limit=32,
            mem_limit="128m", nano_cpus=500_000_000,
            tmpfs={"/workspace": "rw,nosuid,nodev,noexec,size=16m", "/tmp": "rw,nosuid,nodev,size=64m"},
            log_config=LogConfig(type="json-file", config={"max-size": "64k", "max-file": "1"}),
            labels={"trainersync.assessment-job": job_id}, detach=True)
        if not container.put_archive("/workspace", _tar_payload(files)):
            raise RuntimeError("Could not stage submission files")
        container.start()
        try:
            waited = container.wait(timeout=case["timeout_seconds"])
        except Exception as exc:
            try:
                container.reload()
            except DockerException as daemon_exc:
                raise RuntimeError("Sandbox daemon stopped responding") from daemon_exc
            if container.status != "running":
                raise RuntimeError("Sandbox daemon failed while collecting the result") from exc
            try:
                container.kill()
            except DockerException as daemon_exc:
                raise RuntimeError("Could not stop an over-time sandbox") from daemon_exc
            return {"case_id": case["case_id"], "title": case["title"], "points": case["points"],
                    "awarded": 0, "status": "timeout", "exit_code": None, "stdout": "", "stderr": "",
                    "duration_ms": int((time.monotonic() - started) * 1000)}
        stdout = _trim_output(container.logs(stdout=True, stderr=False))
        stderr = _trim_output(container.logs(stdout=False, stderr=True))
        exit_code = int(waited.get("StatusCode", 255))
        actual = stdout.rstrip() if case["ignore_trailing_whitespace"] else stdout
        expected = case["expected_stdout"].rstrip() if case["ignore_trailing_whitespace"] else case["expected_stdout"]
        passed = exit_code == case["expected_exit_code"] and actual == expected
        return {"case_id": case["case_id"], "title": case["title"], "points": case["points"],
                "awarded": case["points"] if passed else 0, "status": "passed" if passed else "failed",
                "exit_code": exit_code, "stdout": stdout, "stderr": stderr,
                "duration_ms": int((time.monotonic() - started) * 1000)}
    except (DockerException, NotFound, RuntimeError) as exc:
        raise RuntimeError("Sandbox execution failed") from exc
    finally:
        if container:
            try:
                container.remove(force=True)
            except Exception:
                pass


@app.post("/internal/v1/execute")
def execute(spec: str = Form(...), submission: UploadFile = File(...),
            authorization: str = Header(default="")):
    settings = _settings()
    expected = "Bearer " + settings["token"] if settings["token"] else ""
    if not expected or not hmac.compare_digest(authorization, expected):
        raise HTTPException(401, "Runner authorization failed")
    try:
        import json
        clean_spec = _validate_spec(json.loads(spec))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(400, "Coding assessment specification is invalid") from exc
    if clean_spec["grading_mode"] != "devops_checks":
        ready, detail = _ready(clean_spec["language"])
        if not ready:
            raise HTTPException(503, f"Sandbox unavailable: {detail}")
    raw = submission.file.read(MAX_UPLOAD_BYTES + 1)
    if not raw or len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Submission must be between 1 byte and 20 MB")
    submission_filename = submission.filename or ""
    if clean_spec.get("project_type") == "devops_project" and not submission_filename.lower().endswith(".zip"):
        raise HTTPException(415, "DevOps project submissions must be a ZIP containing project files and evidence")
    files = _archive_submission(submission_filename, raw, clean_spec["language"], clean_spec.get("project_type", "code"))
    if clean_spec.get("project_type") != "devops_project" and clean_spec["entrypoint"] not in files:
        raise HTTPException(400, "Submission is missing the required entry-point file")
    client = _client() if clean_spec["grading_mode"] != "devops_checks" else None
    job_id = str(uuid.uuid4())
    image = settings["images"].get(clean_spec["language"], "")
    if clean_spec["grading_mode"] != "devops_checks" and not image:
        raise HTTPException(503, "No runtime image is configured for this language; submission was not graded")
    if not RUNNER_SLOTS.acquire(blocking=False):
        raise HTTPException(503, "Sandbox is at capacity; retry grading shortly")
    results = []
    try:
        if clean_spec["grading_mode"] == "devops_checks":
            results = _run_devops_artifact_checks(files, clean_spec["test_cases"])
        elif clean_spec["grading_mode"] == "python_script":
            results = _run_python_script_grader(client, image, settings["runtime"], files, clean_spec, job_id)
        else:
            for case in clean_spec["test_cases"]:
                result = _run_one(client, image, settings["runtime"], clean_spec["language"],
                                  clean_spec["entrypoint"], files, case, job_id)
                results.append({**result, "gate": case.get("gate", "code")})
    except RuntimeError as exc:
        raise HTTPException(503, "Sandbox execution failed; submission was not graded") from exc
    finally:
        RUNNER_SLOTS.release()
    total = sum(case["points"] for case in clean_spec["test_cases"])
    score = sum(case["awarded"] for case in results)
    version = {"python_script": "python-script-v1", "devops_checks": "devops-artifact-v1"}.get(clean_spec["grading_mode"], "coding-runner-v1")
    return {"job_id": job_id, "grader_version": version, "status": "completed",
            "score": score, "max_score": total, "results": results}


@app.post("/internal/v1/project-probe")
def project_probe(payload: str = Form(...), authorization: str = Header(default="")):
    settings = _settings()
    expected = "Bearer " + settings["token"] if settings["token"] else ""
    if not expected or not hmac.compare_digest(authorization, expected):
        raise HTTPException(401, "Runner authorization failed")
    try:
        request = json.loads(payload)
        origin = request["application_url"]
        checks = request["checks"]
        if not isinstance(checks, list) or not 1 <= len(checks) <= 20:
            raise ValueError("Provide 1 to 20 live application checks")
        host, origin_port = _validate_public_https_origin(origin)
        clean = []
        seen = set()
        for row in checks:
            if not isinstance(row, dict):
                raise ValueError("Every live check must be an object")
            check_id = row.get("id")
            title = row.get("title")
            method = row.get("method")
            path = row.get("path")
            gate = row.get("gate")
            status = row.get("expected_status")
            port = row.get("port", origin_port or 443)
            body_match = row.get("expected_body_contains", "")
            parsed_path = urlsplit(path) if isinstance(path, str) else None
            if (not isinstance(check_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", check_id) or
                    check_id in seen or not isinstance(title, str) or not title.strip() or len(title) > 120 or
                    method not in {"GET", "POST"} or not parsed_path or not path.startswith("/") or
                    path.startswith("//") or parsed_path.scheme or parsed_path.netloc or "\\" in path or
                    parsed_path.fragment or any(ord(char) < 33 or ord(char) > 126 for char in path) or
                    any(part == ".." for part in parsed_path.path.split("/")) or len(path) > 500 or
                    gate not in {"application", "deployment_exposure", "acceptance_scenarios"} or isinstance(status, bool) or
                    not isinstance(status, int) or status < 100 or status > 599 or
                    isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535 or
                    not isinstance(body_match, str) or len(body_match) > 1000):
                raise ValueError("A live check contains an invalid ID, title, method, path, gate or expected response")
            if gate == "deployment_exposure" and "port" not in row:
                raise ValueError("Deployment exposure checks require an explicit instructor-approved HTTPS port")
            clean_row = {"id": check_id, "title": title.strip(), "method": method, "path": path,
                "gate": gate, "expected_status": status, "expected_body_contains": body_match, "port": port}
            if "request_json" in row:
                if method != "POST":
                    raise ValueError("Only POST checks may include a JSON request body")
                encoded = json.dumps(row["request_json"], separators=(",", ":"), ensure_ascii=False, allow_nan=False)
                if len(encoded.encode("utf-8")) > 4096:
                    raise ValueError("A live check request body is limited to 4 KB")
                clean_row["request_json"] = row["request_json"]
            seen.add(check_id)
            clean.append(clean_row)
        if (not any(item["gate"] == "application" for item in clean) or
                not any(item["gate"] == "acceptance_scenarios" for item in clean)):
            raise ValueError("Add at least one application check and one acceptance-scenario check")
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise HTTPException(400, str(exc) or "Project probe request is invalid") from exc
    if not RUNNER_SLOTS.acquire(blocking=False):
        raise HTTPException(503, "Sandbox is at capacity; retry project verification shortly")
    try:
        results = _run_public_https_checks(origin, clean)
    finally:
        RUNNER_SLOTS.release()
    return {"status": "completed", "results": results,
        "gates": {gate: ("passed" if all(row["status"] == "passed" for row in results if row["gate"] == gate)
                         else "failed" if any(row["status"] == "failed" for row in results if row["gate"] == gate)
                         else "error")
                  for gate in ("application", "deployment_exposure", "acceptance_scenarios")}}
