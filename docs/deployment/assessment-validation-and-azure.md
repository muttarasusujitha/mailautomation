# LMS assessment validation and Azure infrastructure checks

## What the current code validates

Coding assessments are persisted as MongoDB-backed jobs before the LMS upload
request returns. The trainer service runs two workers by default
(`ASSESSMENT_CODING_WORKERS`, capped at eight; the older
`ASSESSMENT_CAPSTONE_WORKERS` setting remains a fallback), and the isolated assessment
runner allows two concurrent slots by default (`ASSESSMENT_RUNNER_CONCURRENCY`,
capped at eight). The job claim is atomic, so multiple trainer-service
replicas can drain the same queue without intentionally assigning one queued
job twice. A crashed worker's lease can expire and the job can run again, so
processing is at-least-once; score writes target the same submission record.
Transient errors retry up to five times with backoff. A failed execution does
not receive a final score.

Thirty uploads can be accepted and queued, but they are not all executed at
once. With one trainer-service instance and two runner slots, up to two run
concurrently and the rest wait. The ideal lower bound is 15 waves; actual time
depends on each grader, deployment checks, runner capacity, and retries. Scale
both worker and runner slots only after checking host CPU/memory, gVisor and
Docker limits, MongoDB connection limits, and the desired cost. The runner
must remain on its dedicated sandbox host, separate from application and data
hosts.

Deterministic checks can validate configured coding test cases and supported
DevOps artifacts. The read-only Kubernetes verifier can inspect selected
resources in a learner namespace. The isolated runner can check configured
public HTTPS application paths. Ollama feedback is advisory and does not
change deterministic marks. Missing evidence remains pending; reports,
screenshots, or generated plans do not establish live deployment by themselves.
For project capstones, artifact points are stored separately as provisional
evidence. The submission remains `needs_review` with no final score until all
required gates have passing trusted evidence. A retry clears previous final
grade fields before the new run starts.
Kubernetes failures also return a deterministic finding code, observed state,
and a concrete next inspection step (for example, image pull failure,
CrashLoopBackOff, OOMKilled, missing service endpoints, or an incomplete
rollout). These recommendations are tied to the observed check; they do not
claim access to pod logs or root causes that the read-only verifier cannot see.

## Azure validation boundary

The Azure adapter is implemented locally in the cloud-verifier service, but
this project environment has no configured Azure subscription, sandbox
resource-group policy, managed identity, or deployed verifier endpoint. AWS
EC2 credentials, the Kubernetes service account, and the runner service token
are not Azure identities. Until the Azure identity and resource scopes exist,
Azure infrastructure gates remain pending/manual review and cannot produce a
pass or final automated capstone score.

The proposed production boundary is a separate Azure-hosted read-only verifier
(for example, an Azure Container App) with a system-assigned managed identity.
It should use Azure Identity's `DefaultAzureCredential` in Azure and request
only the ARM token needed for management-plane reads. Give that identity the
minimum read role at an isolated per-cohort or per-student resource-group
scope. Do not give it Contributor/Owner, deployment, role-assignment, or secret
read permissions. Individual checks should be allowlisted by resource type
and resource ID, reject scopes outside the assigned sandbox group, and record
the Azure request ID plus bounded evidence. Student code must never receive
the identity token or call the Azure metadata endpoint.

TrainerSync should send a scoped, short-lived verification request to that
verifier over a private path. The verifier must independently authorize the
submission-to-resource-group mapping, perform read-only checks, and return a
signed or mutually authenticated report containing the gate IDs, statuses,
timestamps, resource IDs, and evidence references. TrainerSync must validate
the report against the assessment's configured checks and keep unavailable,
unauthorized, or incomplete evidence pending/error. It must not trust a
student-uploaded JSON report as live evidence.

To enable the Azure adapter safely,
the platform owner must first provide the Azure tenant and subscription IDs,
the dedicated sandbox resource-group naming/ownership policy, the allowed
resource types and assessment checks, the Azure verifier hosting choice, and
network/authentication policy. These identifiers are configuration, not
credentials. The verifier's managed identity and scoped role assignment must
then be created in Azure by an authorized Azure administrator; no client
secret should be added to the LMS or student runner.

## AWS and Azure read-only verifier implementation

The `cloud-verifier` service now implements a narrow set of live state reads.
AWS supports EC2 instance state, EKS cluster state, and RDS instance state.
AWS checks use short-lived STS assumed-role credentials, verify the returned
account and role, and require resource tags `TrainerSyncCourseId`,
`TrainerSyncLearnerId`, and `TrainerSyncResourceName` to match the submitted
check and authenticated participant. Azure supports resource provisioning
state for an allowlisted resource type and VM power state. Azure checks build
the ARM resource ID inside the deterministic per-learner resource group and
use `DefaultAzureCredential`; production should supply a managed identity
with read-only access to only those learner resource groups.

Assessment plans can include explicit provider checks. The model may propose
checks only when the question supplies stable resource identifiers and
expected states; the trainer reviews them before publication. It must not
invent cloud IDs or success criteria. The service fails closed on unknown
resource types, mismatched ownership, missing credentials, provider errors,
or incomplete responses. These checks report observed state but do not run
Terraform apply, change infrastructure, validate arbitrary firewall rules,
read secrets, or replace review of an operational root-cause explanation.

Deployment configuration uses `CLOUD_VERIFIER_TOKEN` (random, at least 32
characters), an `AWS_VERIFIER_ALLOWED_ACCOUNT_IDS` allowlist, and
`AZURE_VERIFIER_ALLOWED_SUBSCRIPTION_IDS` plus
`AZURE_VERIFIER_ALLOWED_TENANT_IDS` allowlists. Each LMS learner record stores
its approved AWS role/account/region/ExternalId and/or Azure tenant/subscription.
AWS requires the EC2/task identity to assume only approved
read-only learner roles. Because the current verifier runs on EC2, Azure uses
protected deployment secrets `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, and
`AZURE_CLIENT_SECRET` for a service principal granted Reader at approved
learner resource groups. Cross-tenant checks require a multi-tenant app
registration with admin consent in each learner tenant. A managed identity can replace the service principal
if the verifier is moved to Azure. LMS admins attach scopes from the LMS Team
portal; uploads and students cannot provide them. Target cloud roles, RBAC
assignments, allowlists, and resource tags still need to be provisioned and
verified in their accounts. Until then, cloud checks return pending/error and
cannot finalize a capstone grade.

## References

- [Microsoft Learn: Managed identities in Azure Container Apps](https://learn.microsoft.com/en-us/azure/container-apps/managed-identity)
- [Microsoft Learn: Manage Azure resources using the Resource Manager REST API](https://learn.microsoft.com/en-us/azure/azure-resource-manager/management/manage-resources-rest)
