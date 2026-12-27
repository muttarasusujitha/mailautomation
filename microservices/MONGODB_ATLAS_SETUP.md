# MongoDB Atlas setup for the microservices stack

TrainerSync uses one Atlas cluster with separate databases and credentials for each stateful service. The production workflow requires 24 unique Atlas users, each granted `readWrite` only on its matching service database. API-only services and workers receive no MongoDB URI. The broad `MONGODB_ATLAS_URL` is reserved for the one-off migration container; it must not be used as a normal service credential.

## Service databases

Keep each database name in the corresponding GitHub Actions repository variable. The checked-in development defaults are:

| Service | Database |
| --- | --- |
| auth-service | `trainersync_auth` |
| automation-service | `automation_service` |
| journey-service | `journey_service` |
| email-service | `email_service` |
| notification-service | `notification_service` |
| trainer-service | `trainer_service` |
| resume-evidence-service | `resume_evidence_service` |
| voice-assistant-service | `voice_assistant_service` |
| interview-service | `interview_service` |
| travel-service | `travel_service` |
| client-requirements-service | `client_requirements_service` |
| curriculum-service | `curriculum_service` |
| lab-cost-service | `lab_cost_service` |
| purchase-order-service | `purchase_order_service` |
| invoice-service | `invoice_service` |
| learning-service | `learning_service` |
| human-review-service | `human_review_service` |
| client-billing-service | `client_billing_service` |
| cost-ledger-service | `cost_ledger_service` |
| agent-control-service | `agent_control_service` |
| intelligence-service | `intelligence_service` |
| linkedin-service | `linkedin_service` |
| scheduler-service | `scheduler_service` |
| workflow-orchestrator-service | `workflow_orchestrator` |

## Atlas access setup

1. Back up the existing `trainersync` database and record the current production connection and deployment settings for rollback.
2. Create the 24 service database users listed by the URI secret names below. Use a distinct username for every service and grant each user only `readWrite` on its matching database. Do not grant `readAnyDatabase`, `readWriteAnyDatabase`, or project-owner access.
3. Create a separate, restricted migration user for the one-off migration job. Store that URI only as the protected `MONGODB_ATLAS_URL` GitHub Actions secret. Do not place it in application-service environments.
4. Add the production host's stable outbound IP to Atlas Network Access. Avoid `0.0.0.0/0` for production.
5. Store each service's Atlas SRV URI as its matching GitHub Actions secret. The URI path must be the same database as the matching repository variable. The deploy workflow checks Atlas host shape, database-name match, and distinct usernames without printing URIs. It cannot inspect Atlas role grants, so verify each grant in Atlas.

Create these GitHub Actions secrets:

`AUTH_SERVICE_MONGODB_URL`, `AUTOMATION_SERVICE_MONGODB_URL`, `JOURNEY_SERVICE_MONGODB_URL`, `EMAIL_SERVICE_MONGODB_URL`, `NOTIFICATION_SERVICE_MONGODB_URL`, `TRAINER_SERVICE_MONGODB_URL`, `RESUME_EVIDENCE_SERVICE_MONGODB_URL`, `VOICE_ASSISTANT_SERVICE_MONGODB_URL`, `INTERVIEW_SERVICE_MONGODB_URL`, `TRAVEL_SERVICE_MONGODB_URL`, `CLIENT_REQUIREMENTS_SERVICE_MONGODB_URL`, `CURRICULUM_SERVICE_MONGODB_URL`, `LAB_COST_SERVICE_MONGODB_URL`, `PURCHASE_ORDER_SERVICE_MONGODB_URL`, `INVOICE_SERVICE_MONGODB_URL`, `LEARNING_SERVICE_MONGODB_URL`, `HUMAN_REVIEW_SERVICE_MONGODB_URL`, `CLIENT_BILLING_SERVICE_MONGODB_URL`, `COST_LEDGER_SERVICE_MONGODB_URL`, `AGENT_CONTROL_SERVICE_MONGODB_URL`, `INTELLIGENCE_SERVICE_MONGODB_URL`, `LINKEDIN_SERVICE_MONGODB_URL`, `SCHEDULER_SERVICE_MONGODB_URL`, and `WORKFLOW_ORCHESTRATOR_MONGODB_URL`.

Keep the matching database names in repository variables: `AUTH_MONGODB_DB_NAME`, then `<SERVICE>_MONGODB_DB_NAME` for every other service. Never put connection URIs in source control, logs, screenshots, or chat.

## Migration and cutover

Creating users and database names does not migrate any records. Keep production on its current settings until each service's collection ownership has been reviewed, cross-domain access has been removed or mediated by owner APIs, and its data copy has been verified.

The domain migration utility defaults to dry-run. For each domain, pause writes, run a reviewed backup and copy, compare the reported source and target IDs, then point only that service at its scoped database. Keep the original `trainersync` data intact for rollback. The LMS-specific procedure and general domain migration command are documented in [`docs/MICROSERVICES_ARCHITECTURE.md`](../docs/MICROSERVICES_ARCHITECTURE.md).

The deploy workflow fails closed until both repository variables are set to `true` after their stated checks:

- `MONGODB_ATLAS_MIGRATION_VERIFIED`: the existing production data is backed up, migrated to Atlas, and verified.
- `SERVICE_DB_CUTOVER_VERIFIED`: every service domain has a verified copy and the runtime services are using their scoped database credentials.

Do not set either variable merely to make deployment pass. This workspace has not performed the production copy or service cutover. Keep the previous database available until production flows, counts, and rollback behavior are verified.

## Local development

`microservices/.env.example` lists the service URI settings and database names. The compose file supports a shared `MONGODB_ATLAS_URL` fallback for local development only. That fallback is not a production isolation mechanism. For a local deployment that tests database isolation, provide distinct per-service URIs and databases instead.
