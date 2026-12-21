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

## Identity configuration

AWS configuration:

- `AWS_VERIFIER_ROLE_ARN`: a role in the expected account with only required
  Describe/ListTags actions. The verifier host identity may assume this role.
- `AWS_VERIFIER_ACCOUNT_ID`: expected 12-digit account ID, checked against
  STS before each check batch.
- `AWS_VERIFIER_REGION`: region to inspect.
- `AWS_COST_ALLOCATION_TAGS_ACTIVE`: keep `false` until all three required
  `TrainerSyncCourseId`, `TrainerSyncLearnerId`, and `TrainerSyncResourceName`
  cost-allocation tags have been activated in Cost Explorer. Cost checks stay
  errors until an operator confirms this setting; this avoids treating an
  inactive tag filter as a trustworthy zero-spend result.

Azure configuration:

- `AZURE_VERIFIER_SUBSCRIPTION_ID`: subscription containing the isolated
  participant resource groups.
- Run the verifier on an Azure host with a managed identity assigned Reader
  access only to approved participant resource groups. If it runs on the
  current EC2 host, configure `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, and
  `AZURE_CLIENT_SECRET` only as protected deployment secrets for a service
  principal with Reader access limited to participant resource groups. Do not
  put the secret in the LMS, frontend, student upload, or assessment runner.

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
