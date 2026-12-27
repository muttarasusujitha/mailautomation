# Isolated coding-assessment runner

This service executes trainer-authored coding checks against student
uploads. It must run on a **dedicated sandbox host**, separate from TrainerSync
application and database hosts. Do not add this service or its Docker socket to
the production application Compose stack.

## Host requirements

- A dedicated EC2 instance or equivalent with no application data or credentials.
- Docker Engine with the `runsc` (gVisor) runtime installed and registered.
- Preloaded execution images for each enabled language, referenced by immutable
  `@sha256:` digest. Do not permit the runner to pull arbitrary images.
- Host firewall/security group permits TCP 8120 only from the TrainerSync
  application security group. Do not expose the port publicly. Set
  `ASSESSMENT_RUNNER_BIND_ADDRESS` to the runner host's private VPC address;
  Compose defaults to loopback if it is omitted.
- `ASSESSMENT_RUNNER_TOKEN` is a unique random secret with at least 32 characters;
  set the same value in trainer-service and this runner, using deployment secrets.

The runner uses the host Docker socket to create short-lived sandboxes. That
socket grants host-level control, so the dedicated host boundary is mandatory.
Each student process runs in a new container with `runsc`, no network, no
credentials, a read-only root filesystem, a non-root user, dropped Linux
capabilities, resource limits, bounded logs, and forced cleanup.

Project capstones can also run instructor-authored HTTPS checks against the
individual learner's deployed application URL. The deployment-exposure agent
checks the exact instructor-specified port (including a custom port such as
5143), expected HTTP status, and configured response text. It pins the resolved
public IP for each request, rejects non-public addresses, uses TLS validation,
does not follow redirects, and sends only configured synthetic GET/POST
requests without credentials. The runner host therefore needs outbound TCP to
the instructor-approved HTTPS port. Keep its network isolated from
application/database hosts; do not provide student URLs that point to
production systems. The port and response criteria must come from the
instructor-authored check; the verifier does not infer or invent them.

## Configuration

- `ASSESSMENT_RUNNER_TOKEN`: shared service token; required.
- `ASSESSMENT_RUNNER_CONCURRENCY`: concurrent grading/live-check slots; defaults
  to 2 and is capped at 8.
- `ASSESSMENT_SANDBOX_RUNTIME`: must be `runsc`; no fallback runtime is allowed.
- Optional image variables for enabled runtimes, each locally available and
  pinned by digest: `ASSESSMENT_RUNNER_PYTHON_IMAGE`,
  `ASSESSMENT_RUNNER_BASH_IMAGE`, `ASSESSMENT_RUNNER_NODE_IMAGE`,
  `ASSESSMENT_RUNNER_TYPESCRIPT_IMAGE`, `ASSESSMENT_RUNNER_JAVA_IMAGE`,
  `ASSESSMENT_RUNNER_GO_IMAGE`, `ASSESSMENT_RUNNER_C_IMAGE`,
  `ASSESSMENT_RUNNER_CPP_IMAGE`, and `ASSESSMENT_RUNNER_RUST_IMAGE`.

## TrainerSync deployment connection

The normal production Compose stack does not start this service. CI builds and
publishes the runner application image, while the runner itself must be deployed
separately on the dedicated sandbox host. After that host is hardened and its
private network rule allows only the TrainerSync application host, configure:

- GitHub Actions repository variable `ASSESSMENT_RUNNER_URL` to the runner's
  private `http://<private-address>:8120` endpoint.
- GitHub Actions repository secret `ASSESSMENT_RUNNER_TOKEN` to the same unique
  32-character-or-longer token configured on the sandbox host.

The deployment workflow writes these values into the application host's
protected `microservices/.env`. Leaving them blank keeps coding assessment
publishing blocked and grading unavailable; it does not silently fall back to
AI scoring or run student code on the application host. Before enabling a
language, verify its `/health?language=<name>` endpoint reports `ready` from the
TrainerSync network. The runner's general `/health` check requires at least one
runtime image, while a coding assessment requires its specific language image.

Initial language packs support Python, Bash, JavaScript, TypeScript, Java, Go,
C, C++17, and Rust for self-contained standard-input/output tasks. Each enabled
language needs a preloaded immutable image containing its runtime and, for
compiled languages, its compiler. External dependency downloads are disabled.
Multi-module projects, arbitrary package installation, and ecosystem tooling are
not included in these starter packs.

Python assessments may instead attach an instructor-authored grader script. The
script must define `grade(project_dir)` and return one item per configured scored
check, for example:

```python
from pathlib import Path
import importlib.util

def grade(project_dir):
    # Example assignment contract: solution.py defines add(a, b).
    path = Path(project_dir) / "solution.py"
    if not path.is_file():
        return [
            {"case_id": "case-1", "passed": False, "message": "solution.py is missing"},
            {"case_id": "case-2", "passed": False, "message": "solution.py is missing"},
        ]
    spec = importlib.util.spec_from_file_location("student_solution", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    checks = [("case-1", lambda: module.add(2, 3) == 5),
              ("case-2", lambda: module.add(-2, 3) == 1)]
    results = []
    for case_id, check in checks:
        try:
            results.append({"case_id": case_id, "passed": bool(check()), "message": "assertion evaluated"})
        except Exception as exc:
            results.append({"case_id": case_id, "passed": False, "message": type(exc).__name__})
    return results
```

Only the script's boolean `passed` result is used for scoring; point values and
check IDs come from the saved assessment. The script is limited to 64 KB, runs
inside the same gVisor sandbox as the submission, has no network or credentials,
and has an 8-second execution limit. It must use the Python standard library and
return exactly one result per configured check. Script errors or malformed
results leave the attempt unscored. Custom scripts currently grade Python
submissions; other runtimes use fixed input/output checks.

The LMS also supports a **DevOps project assessment** mode. Students submit one
ZIP containing supported text/configuration files and optional screenshots.
Alongside exact file assertions and Kubernetes manifest checks, trainers can
select bounded structure checks for Dockerfiles, Terraform plan JSON, Ansible
playbooks, Prometheus scrape configs, Grafana dashboards, SonarQube quality-gate
reports, CloudFormation templates, and generic JSON/YAML fields. The
`microservices_compose` check compares an uploaded Compose file with trainer-
authored application-service boundary names, dependency edges and healthcheck
requirements; it also rejects privileged services and host Docker-socket mounts
by default. The contract must name at least two application services. Databases,
Redis and brokers do not count as application boundaries. If only one expected
application service is present, the specialist reports
`monolith_or_insufficient_service_split`. That classification is based on
submitted configuration and is not proof about source-code ownership or runtime
independence. It also flags named application services that share an identical
image/build and process command; distinct definitions are still only evidence
of a multi-service candidate and must be checked against live runtime evidence.
It validates the submitted architecture file only and does not start or prove
the services are running. YAML parsing
rejects aliases/anchors and duplicate keys. These checks validate uploaded
artifact syntax/shape only: a report or plan file does not prove that a cloud
resource is deployed, a service is reachable, or a security control is active.

Security and observability artifact gates are evaluated by separate
`SecurityValidationAgent` and `ObservabilityValidationAgent` roles. The
security agent checks only instructor-configured non-root Dockerfile, exact
structured-field, and forbidden-text assertions. The observability agent checks
Prometheus scrape configuration and Grafana dashboard query structure. These
submission checks do not claim that a running service is secure or monitored;
the live security and observability gates need separate live evidence.

Capstone reports keep the review sequence visible: **Microservices**, **Code**,
submitted artifacts, live infrastructure, deployed application/port, then
live microservice readiness, security and operations. The submitted microservice
gate checks the Compose architecture through the dedicated microservices
validation specialist; a separate required runtime gate checks
configured Kubernetes deployment readiness/service endpoints or an HTTPS
readiness/integration response with an instructor-defined body assertion. It
does not prove arbitrary private service-to-service traffic unless the submitted
application's readiness/integration endpoint reports those dependencies and the
instructor checks that response. Microservices evidence requires at least one configured
`microservices_compose` check for required services, dependencies, health checks,
and selected unsafe settings. Code evidence must come from code execution checks
or an instructor-authored Python project grader; a file-presence check cannot
satisfy the Code gate. The Python grader can test multiple files in the submitted
ZIP. Submitted security and observability configurations have their own gates;
they cannot pass the separate live security or observability gates. Missing
checks remain pending and block the final capstone score. Trainers still author
the project-specific expected behavior; the grader does not infer a correct
architecture or output from arbitrary files.

A separate read-only Kubernetes verifier can inspect named deployment rollout
and pod health (including CrashLoopBackOff, ImagePullBackOff, and OOMKilled
signals), service endpoints, LoadBalancer address assignment, completed jobs,
ingress addresses, and ready node counts. It does not deploy student files,
execute `kubectl`, apply manifests, run Terraform, or read Kubernetes Secrets.
Screenshots remain supporting evidence and are not proof of live state.
Screenshot review is an Ollama advisory only: configure
`OLLAMA_VISION_MODEL` to an installed vision model; without it, screenshots are
not visually interpreted.

The Kubernetes verifier includes separate `SecurityValidationAgent` and
`ObservabilityValidationAgent` roles. Live security checks inspect the exact
learner Deployment's pod/container security context, NetworkPolicy presence,
or disabled service-account token automount. Live observability checks query a
fixed Prometheus API path on port 9090 at a trainer-named Service in that same
learner namespace. They require the exact trainer-provided job to have healthy
targets or the exact alert rule to be loaded. The verifier accepts no arbitrary
URL, credentials, or cross-namespace target. These checks provide live
Prometheus evidence; they do not claim to validate centralized logs, traces,
Grafana authentication, or alert delivery.

Tool checks are adapters, not a claim of universal understanding. AWS resource
state, a Terraform apply, live Grafana/Prometheus APIs, SonarQube authentication,
application-specific outputs, and troubleshooting explanations need dedicated
read-only integrations or explicit instructor-reviewed acceptance checks.
Unknown or missing evidence must remain pending/manual review; it must not be
treated as a pass. Do not give student submissions cloud credentials, live
cluster access, infrastructure apply permissions, or arbitrary Docker execution.

## Execution endpoint

`POST /internal/v1/execute` accepts a multipart `spec` JSON value and one
`submission` file. Standard checks use fixed language commands, piped input, and
exact expected output/exit-code comparisons. The Python script mode executes the
trainer-authored grader in the same restricted sandbox and validates its
structured pass/fail result IDs; it does not run that script on the application
host. Responses contain bounded output, per-check points, and an overall score.
