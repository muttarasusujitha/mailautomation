# Read-only Kubernetes capstone verifier

This service checks live Kubernetes objects for one learner at a time. It has
no create, update, delete, exec, log, or Secret access. Deploy it inside the
target cluster so it uses its mounted service-account identity; do not expose
it publicly.

## Checks

Trainer-authored checks can inspect a named `Deployment` rollout and its pods,
ready `Service` endpoints, `LoadBalancer` assignment, `Job` completion, an
`Ingress` address, or the count of Ready/schedulable cluster nodes. The
container-validation agent can also compare explicitly specified container
image, declared port, CPU/memory requests and limits against a named container
in a learner's Deployment. When an image is specified, it additionally checks
that all selected learner pods are Ready and run the requested image (including
the digest when the expectation is digest-pinned).
The service does not run student code and does not change cluster resources.
Kubernetes manifest syntax and common object structure are checked separately
by the assessment runner. A live check only proves the selected observed
condition; it does not prove every cloud, firewall, security, monitoring, or
recovery requirement.

Each course/learner pair maps to the stable namespace
`tscap-<first 20 hex characters of SHA256(course_id:learner_id)>`. The LMS Team
portal displays that namespace. Use a separate namespace per learner and never
put two learners' resources in the same namespace.

## Cluster setup

1. Create namespace `trainersync-system` and a Kubernetes Secret named
   `trainersync-kubernetes-verifier` with key `token`. The token must be a
   random value of at least 32 characters; store the same value as the GitHub
   Actions secret `KUBERNETES_VERIFIER_TOKEN`.
2. Deploy `k8s/verifier.yaml`. Keep its `ClusterIP` Service private and permit
   inbound traffic only from the TrainerSync application network.
3. Export a roster CSV with `course_id,learner_id` columns, then run
   `python provision_namespaces.py roster.csv --context <your-context>`.
   Review the context and type `APPLY`. The script creates the learner
   namespaces and only the read-only Role/RoleBinding needed by the verifier.
   It never deletes resources or deploys learner workloads. For one namespace,
   `k8s/learner-namespace-rbac.yaml` is available as a template.
4. Set GitHub Actions variable `KUBERNETES_VERIFIER_URL` to a private HTTPS URL
   reachable from TrainerSync. Do not use a public, unauthenticated endpoint.
5. Keep the verifier token and Kubernetes service-account token out of learner
   namespaces, uploads, logs, and browser code.

The TrainerSync service submits only the course ID, learner ID, derived
namespace, and trainer-authored resource names. The verifier independently
checks that the namespace hash matches the learner. A missing/unreachable
verifier leaves the infrastructure gate pending or in error; it never counts
as a pass.

## Supported trainer check JSON

```json
[
  {"id":"deployment","title":"API rollout ready","check_type":"deployment_ready","name":"api","minimum":2},
  {"id":"pod-health","title":"API pods are healthy","check_type":"deployment_pods_healthy","name":"api","minimum":2},
  {"id":"service","title":"API has ready endpoints","check_type":"service_endpoints","name":"api","minimum":2},
  {"id":"load-balancer","title":"Public service has an assigned address","check_type":"service_load_balancer","name":"web","minimum":1},
  {"id":"smoke-job","title":"Smoke job completed","check_type":"job_complete","name":"smoke-test","minimum":1},
  {"id":"ingress","title":"Ingress has an address","check_type":"ingress_ready","name":"api","minimum":1},
  {"id":"nodes","title":"At least two nodes are Ready and schedulable","check_type":"nodes_ready","name":"cluster","minimum":2}
]
```

An instructor can add an exact container-parameter check when the assignment
states the expected values. Parameters are optional individually, but at least
one explicit expected value is required. No missing value is guessed:

```json
{
  "id": "api-container",
  "title": "API container matches the deployment specification",
  "check_type": "container_parameters_match",
  "gate": "kubernetes_workloads",
  "name": "api",
  "container_name": "api",
  "minimum": 1,
  "parameters": {
    "image": "registry.example/api@sha256:0123456789abcdef",
    "container_port": "5143",
    "requests.cpu": "250m",
    "limits.memory": "512Mi"
  }
}
```

The supported parameter keys are `image`, `container_port`, `requests.cpu`,
`limits.cpu`, `requests.memory`, and `limits.memory`. Values are compared with
the learner-scoped Deployment spec. An image expectation also verifies ready
runtime containers, so a correct template alone does not pass if the live pods
are stale, unready, or running another image.

The separate deployment-exposure agent checks an instructor-configured HTTPS
port and response from the learner's public application URL. For example, a
trainer may specify port `5143`, `GET /health`, HTTP `200`, and body text
`healthy`; the runner probes HTTPS at that port and records the observed status
and body match. The port must be explicitly supplied by the trainer for this
gate.

`minimum` means minimum available replicas, ready endpoints, successful jobs, or
is not used for ingress or pod health. `deployment_pods_healthy` reports common
container waiting/termination reasons such as `CrashLoopBackOff`,
`ImagePullBackOff`, and `OOMKilled`, plus relevant pod events. `nodes_ready`
returns only a ready-node count and requires a cluster-scoped `list` permission
on nodes; it does not return node names. Names are Kubernetes object names
except for `nodes_ready`, where `name` is an ignored placeholder. Checks are
capped at 20 per assessment and are executed independently for every participant.

These checks verify observed Kubernetes state; they do not prove a student's
root-cause explanation or validate every AWS, Docker, Terraform, Ansible,
Prometheus, Grafana, or SonarQube requirement. Those need assignment-specific
artifact expectations, application probes, or read-only integrations with the
relevant service. Missing evidence remains pending/error rather than passing.

## Security and observability agents

`SecurityValidationAgent` reports live evidence for configured pod security
context, NetworkPolicy presence, and disabled service-account token automount.
The instructor must choose the checks required by the assignment; an omitted
security control is not inferred as passing.

`ObservabilityValidationAgent` supports two live Prometheus checks: require at
least the configured number of healthy targets for an exact job name, or verify
that an exact alert rule is loaded. The `name` is the Prometheus Service in the
same learner namespace; `expected_value` is the exact job or alert name. The
agent sends only fixed GET requests to that Service on TCP 9090, caps response
size, and does not accept a URL, credentials, or cross-namespace target. Allow
the verifier pod to reach that learner-local Service on TCP 9090 where network
policy permits it. `KUBERNETES_CLUSTER_DOMAIN` may override the default
`cluster.local` DNS suffix for clusters that use a different service domain.
These checks do not prove logs, traces, Grafana authentication, or alert
delivery.

Example:

```json
[
  {"id":"prom-targets","title":"Prometheus scrapes the API","check_type":"prometheus_targets_healthy","gate":"observability","name":"prometheus","expected_value":"api","minimum":1},
  {"id":"prom-alert","title":"API alert rule is loaded","check_type":"prometheus_alert_rule_loaded","gate":"observability","name":"prometheus","expected_value":"ApiUnavailable","minimum":1},
  {"id":"api-security","title":"API uses restricted pod settings","check_type":"deployment_pod_security","gate":"security","name":"api","minimum":1}
]
```
