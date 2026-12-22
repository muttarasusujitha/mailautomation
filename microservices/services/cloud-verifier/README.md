# Read-only AWS/Azure assessment verifier

This service checks explicitly configured cloud states for an LMS participant.
It never deploys, mutates resources, executes student code, reads secrets, or
accepts uploaded screenshots as proof. Keep it private on the TrainerSync
network and set a random `CLOUD_VERIFIER_TOKEN` of at least 32 characters.

## Supported checks

- AWS: EC2 instance state, EKS cluster state, and RDS instance state.
- Azure: provisioning state for allowlisted ARM resource types and VM power
  state. Resource paths are relative to the participant resource group.
- AWS Cost Explorer actual unblended cost filtered by the participant's course,
  learner, and resource-name cost-allocation tags.
- Azure Cost Management actual cost scoped to the deterministic participant
  resource group.

Every AWS resource must have tags `TrainerSyncCourseId`,
`TrainerSyncLearnerId`, and `TrainerSyncResourceName` matching the check. Azure
uses `tscap-<sha256(course_id:learner_id)[:20]>` as the participant resource
group. The verifier refuses resources outside the requested participant scope.

Cost checks require a trainer-authored budget, billing currency, and completed
date interval. AWS allocation tags must be activated for billing before they
can filter Cost Explorer results. The AWS verifier role needs `ce:GetCostAndUsage`
in addition to the describe/tag permissions above. Azure identity needs
Cost Management read access scoped to participant resource groups. Missing,
empty, malformed, delayed, or mixed-currency billing results are errors and
cannot pass as zero spend. Results reflect provider-reported charges and may
lag actual usage; this is a historical budget check, not a real-time spending
alarm or a guarantee against future charges.

## Per-learner access configuration

The LMS team binds cloud scopes to an enrolled learner through
`PUT /trainers/learning-team/courses/{course_id}/learners/{learner_id}/cloud-access`.
Only an authenticated LMS administrator can write this mapping. Assessment
uploads cannot specify a role, subscription, external ID, resource group, or
credential. The TrainerSync service loads the mapping from its learner record
and sends it to the private verifier with the internal bearer token. The LMS
course response exposes only linked/not-linked status, never the stored AWS
ExternalId.

Example request body (include only the provider scopes being added or changed):

```json
{
  "aws": {
    "role_arn": "arn:aws:iam::123456789012:role/TrainerSyncAssessmentReadOnly",
    "account_id": "123456789012",
    "region": "ap-southeast-2",
    "external_id": "the-value-configured-in-that-role-trust-policy"
  },
  "azure": {
    "tenant_id": "00000000-0000-0000-0000-000000000000",
    "subscription_id": "11111111-1111-1111-1111-111111111111"
  }
}
```

AWS setup:

- Add every approved learner account to `AWS_VERIFIER_ALLOWED_ACCOUNT_IDS`.
- For each learner account, deploy
  [`aws-readonly-role.yaml`](../../../docs/deployment/cloud-verifier/aws-readonly-role.yaml).
  Use the exact role ARN of the TrainerSync EC2 instance profile as
  `TrainerSyncVerifierRoleArn`. Generate one ExternalId (for example,
  `openssl rand -hex 32`), enter it as the stack parameter, and save the same
  value in that learner's LMS scope. Use a unique `RoleName` for each learner
  when several learners share one AWS account. Save the stack's `RoleArn`
  output in the LMS scope too. Turn on `EnableCostChecks` only when that
  account needs cost evidence.
- Give the cloud-verifier host/task identity `sts:AssumeRole` only for approved
  student role ARNs. Each student role trust policy must trust that platform
  principal and require the matching `sts:ExternalId`.
- Give each student role only the needed EC2/EKS/RDS describe/list actions; add
  `ce:GetCostAndUsage` only if cost checks are assigned. No write actions or
  student access keys are needed. The service assumes the role for 15 minutes
  and verifies the returned STS account and role before reading resources.
- AWS resources must carry the three learner/course/resource tags described
  above. Each learner's configured region is used for live state checks.
- `AWS_COST_ALLOCATION_TAGS_ACTIVE`: keep `false` until all three required
  `TrainerSyncCourseId`, `TrainerSyncLearnerId`, and `TrainerSyncResourceName`
  cost-allocation tags have been activated in Cost Explorer. Cost checks stay
  errors until an operator confirms this setting; this avoids treating an
  inactive tag filter as a trustworthy zero-spend result.

Azure configuration:

- Add every approved tenant to `AZURE_VERIFIER_ALLOWED_TENANT_IDS` and every
  subscription to `AZURE_VERIFIER_ALLOWED_SUBSCRIPTION_IDS`.
- Deploy [`azure-reader.bicep`](../../../docs/deployment/cloud-verifier/azure-reader.bicep)
  at each learner's generated resource group, with the verifier identity's
  service-principal object ID in that tenant. This grants Reader only at that group scope;
  set `enableCostChecks=true` only for a learner with an approved budget check.
- Assign the verifier identity Reader at each learner's deterministic resource
  group (`tscap-<sha256(course_id:learner_id)[:20]>`). The UI shows this exact
  group name. Do not grant the identity subscription-wide access if group-level
  assignments meet the task requirements.
- Run the verifier on an Azure host with managed identity where possible. If
  it runs on EC2, configure `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, and
  `AZURE_CLIENT_SECRET` only as protected deployment secrets. Cross-tenant
  learners require a multi-tenant app registration/service principal and admin
  consent in each approved tenant; configure that tenant's service-principal
  object ID in the Bicep deployment. Do not put the secret in the LMS,
  frontend, student upload, or assessment runner.

After an LMS administrator saves a mapping, the next individual submission
uses that learner's account/subscription and expected course/learner resource
scope. A missing mapping, denied provider permission, absent resource, or
unreachable provider is an error/pending gate, never a pass. This is read-only
verification; the system does not create the learner's cloud account, deploy
resources, or retain cloud user passwords/access keys.

The TrainerSync service calls `/internal/v1/check` with the shared bearer token
and the course, learner, deterministic namespace, and trainer-approved checks.
When token, provider identity, or scope is unavailable, reports remain pending
or error. They never become a pass based on a learner-provided claim.

## Current boundary

The verifier code and deployment wiring are present locally. The AWS role,
Azure managed identity, tags, resource groups, and target provider connectivity
still need setup in the cloud accounts. It does not currently validate arbitrary
firewall rules, Terraform apply output, IAM permission correctness, Grafana,
Prometheus, Ansible execution, or SonarQube server state.
