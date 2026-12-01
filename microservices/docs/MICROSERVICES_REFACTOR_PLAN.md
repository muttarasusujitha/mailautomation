# Microservices refactor

## Objective

Make each backend business domain independently deployable, with one service owning its data and explicit HTTP or event contracts between services. Keep the React application as the user-facing client shell.

## Current state found in the repository

- The backend is already split into nine API services behind the Nginx gateway.
- Docker Compose and the deployment workflow start the backend as one coordinated stack.
- Every service currently uses the same MongoDB database name, `trainersync`.
- Services read and write collections used by other services. For example, `requirements` is accessed from core-api, email-service, trainer-service, document-service, and scheduler-service. `email_logs` is accessed across core, document, email, intelligence, meet-bot, notification, scheduler, and trainer services.
- Large workflow modules remain inside services. `email-service/app/routes/inbox.py` and `trainer-service/app/routes/shortlists.py` contain many unrelated workflow responsibilities.

This makes the deployment service-oriented, but data ownership and release independence are incomplete.

## Target boundaries

1. Each domain has one owning service and one database namespace. Other services never read or write that service's Mongo collections directly.
2. Synchronous requests use versioned internal APIs. Asynchronous work uses durable, idempotent events through the existing Redis/Celery infrastructure where appropriate.
3. Each service can be built, deployed, and rolled back without rebuilding or restarting unrelated services.
4. Large route modules are split along business-domain boundaries while preserving API compatibility during migration.
5. The frontend remains one React client shell; it calls the gateway and does not own backend business rules.

## Migration sequence

1. Define and enforce a provisional collection owner for every Mongo collection.
2. Add owner-service APIs for cross-service reads and writes; replace direct collection access with those contracts.
3. Move each collection into its owner's database namespace using an idempotent backfill, verification counts/checksums, and a controlled read cutover. Preserve the current database until each cutover is verified.
4. Split oversized workflow modules into domain modules and, where boundaries justify it, separate services.
5. Change CI/CD to build and deploy only affected services, with explicit dependent-service handling.
6. Verify service ownership, API/event contracts, migration consistency, and independent deployment paths.

## First data-ownership candidates

These are starting points from current collection usage, not final assignments:

- **auth-service:** users, sessions, OAuth state, rate limits.
- **core-api:** customers, requirements, journeys, subscriptions, webhooks, and requirement lifecycle state.
- **trainer-service:** trainer profiles, matching, shortlists, slots, and trainer workflow state.
- **document-service:** uploaded file metadata and binary/object storage; it should stop writing trainer and requirement collections directly.
- **email-service:** email/inbox records, send locks, synchronization state, and conversation workflow.
- **notification-service:** WhatsApp and Teams delivery records.
- **intelligence-service:** lead/search records and AI analysis data.
- **scheduler-service:** scheduler-owned task state only; business records should be read through owning-service APIs.

## Constraints

- Do not switch services to empty databases before cross-service access has been removed and existing data has been copied and verified.
- Do not delete or overwrite current collections as part of a cutover.
- The local MongoDB service was unavailable during this audit, so live record counts and data-copy verification remain pending.

## Implemented progress

- **Notification delivery-log boundary:** notification-service now exposes token-protected internal contracts for paginated WhatsApp/Teams log reads, WhatsApp metrics, and development log clearing. Core-api calls these contracts for its legacy logs endpoints and dashboard metrics; its database-clear endpoint no longer deletes notification-owned collections directly. Notification indexes and data remain in the existing shared `trainersync` database during this transition.
- **Intelligence data boundary:** intelligence-service now exposes token-protected, date-bounded AI usage reads and dashboard summaries for its client and trainer leads. Core-api uses those contracts for dashboard analytics, and its development clear endpoint delegates those lead deletes to intelligence-service.
- **Deployment prerequisite:** `INTERNAL_SERVICE_TOKEN` must be set to the same non-empty value in core-api and notification-service. The current local environment contains a configured value; `.env.example` documents the variable.
- **Remaining ownership work:** other shared collections, service-specific database namespaces, safe data backfills and verification, oversized route splits, and changed-service-only deployment are still outstanding. This slice does not establish that the application is fully microservices yet.
