# TrainerSync service architecture and completion status

## Honest status

TrainerSync is a **microservices-based application with shared-data and domain-boundary migration still in progress**. Several APIs have their own process, image tag, health check, and deployment unit. Newly extracted images still package the broader core, trainer or intelligence source tree, and most services share a MongoDB database, so separate deployment does not yet mean independent code and data ownership.

“100% complete” cannot be guaranteed as a reliability claim. The practical completion target is: clear ownership for every domain, no cross-service writes to another service’s data, versioned contracts, independently deployable services, resilient communication, and observed production SLOs.

## Runtime inventory

The source of the Compose topology is [`microservices/docker-compose.yml`](../microservices/docker-compose.yml). It defines 21 application-facing service entries, including the gateway:

| Runtime service | Current responsibility | Boundary status |
| --- | --- | --- |
| `auth-service` | Accounts, roles, sessions and authentication | Separate API and auth database; strongest current boundary |
| `core-api` | Client portal, pipeline, journeys, dashboard, automations, logs and orchestration endpoints; requirements/customers remain for internal compatibility callers | Separate process, still a broad business API |
| `client-requirements-service` | Public customer and requirement APIs | Separate process, image tag and gateway upstream; still packages core-api source and shares its database |
| `trainer-service` | Trainer profiles, matching, resumes, shortlists, finance approvals and voice workflows | Separate process, with ToC, PO, invoice, LMS, interview and travel routers removed |
| `curriculum-service` | ToC generation, knowledge routes and ToC delivery | Separate process, image tag and gateway upstream; packages trainer-service source and shares its database |
| `lab-cost-service` | Pricing catalog, quote requests and lab-cost workbook generation | Separate process, image tag and gateway upstream; packages trainer-service source and shares its database |
| `purchase-order-service` | PO generation, download, send and acknowledgement | Separate process, image tag and gateway upstream; packages trainer-service source and shares its database |
| `invoice-service` | Invoice lifecycle and invoice-from-PO compatibility route | Separate process, image tag and gateway upstream; packages trainer-service source and shares its database |
| `learning-service` | LMS materials, assessments, submissions, grading jobs and records | Separate process, image tag, grading workers and gateway routes; packages trainer-service source and shares its database |
| `interview-service` | Interview scheduling, reminders and notes | Separate process, image tag and gateway upstream; packages trainer-service source and shares its database |
| `travel-service` | Flight/bus search, bookings and itinerary/payment endpoints | Separate process, image tag and gateway upstream; packages trainer-service source and shares its database |
| `email-service` | Gmail, inbox, email conversations and reply automation | Separate process; calls other APIs |
| `notification-service` | WhatsApp and Teams notifications | Separate process |
| `intelligence-service` | AI categorisation, assistant and non-LinkedIn intelligence routes | Separate process; depends on external model and data services |
| `linkedin-service` | LinkedIn search APIs, saved-account browser session, automatic client/trainer collection and lead storage | Separate process, image tag and persistent account volume; packages intelligence-service source and shares its database |
| `document-service` | Resume parsing, PDF and Excel generation | Separate process |
| `scheduler-service` | Scheduling API and scheduled work | Separate process |
| `meet-bot-service` | Meeting attendance automation | Separate process |
| `cloud-verifier` | Scoped cloud-capstone checks | Separate process; learner access must remain read-only and scoped |
| `workflow-orchestrator-service` | Durable workflow state, specialist task leases, step evidence, retries and explicit approval gates | New deterministic control-plane API; workers claim only their assigned, current step |
| `gateway` | Public ingress and routing | Separate edge process |

Compose also runs infrastructure and worker processes: Redis, Ollama/model initialization, Celery worker/beat, and ten role-specific agent-worker containers. The workflow orchestrator is a deterministic control service, not an eleventh LLM agent. Scheduled Celery fan-out now calls the orchestrator, which concurrently dispatches authenticated work to the ten role workers and persists one role-by-role orchestration record in its own `workflow_orchestrator` database. The workers still execute their existing role-scoped discovery and decision code, and are not yet migrated to claim individual workflow steps through the orchestrator's lease API. The assessment runner and Kubernetes verifier have separate deployment definitions and are **not** part of the main Compose application stack; they must be deployed and health-checked separately before their live validation features are considered active.

The workflow API is internal-only by token. `POST /api/v1/workflows/dispatch-agents` owns the scheduled ten-worker fan-out and persists role results and failures; `GET /api/v1/workflows/runs` reads that orchestration history. `POST /api/v1/workflows` creates a bounded plan with an idempotency key, role/task allowlists, ordered steps and optional human gates; workers can claim the current step and complete it with evidence. Claims use expiring leases, so a crashed worker's step can be reclaimed. Approval and retry routes require the separate `WORKFLOW_APPROVER_TOKEN`; configure that value only in a trusted backend that has already verified the approver's application role. The API rejects secret-shaped fields so cloud credentials belong in the scoped verifier, not workflow records.

## Current coupling that prevents a “complete” claim

1. `trainer-service` still combines trainer, resume, matching, shortlist, finance approval and voice workflows. ToC, lab-cost, PO, invoice, LMS, interview and travel APIs now run as separate processes through gateway routes.
2. `core-api` still registers customer and requirement routes for internal compatibility, along with client portal, trainer membership, journeys, automation, dashboard, logs, client pipeline, database and orchestration routes. Public customer and requirement traffic is routed to `client-requirements-service`.
3. Client LMS portal reads/downloads now cross an authenticated `core-api` → `learning-service` HTTP contract; `core-api` no longer reads LMS collections or GridFS directly. Core pipeline, dashboard and invoice-generation flows now read/update purchase-order data through the PO service and read invoices through the invoice service. Learning still uses the legacy shared database by default until its data is copied and the deployment explicitly sets `LEARNING_SERVICE_MONGODB_DB_NAME=learning_service`. Other services also use shared business data, so database ownership is not yet complete.
4. Scheduled Celery fan-out now goes through the workflow orchestrator. Scheduler Mail 1 retry candidates/claims, ToC-correction lifecycle, interview no-show outcomes, pre-meeting reschedule checks, WhatsApp reminder log lifecycle, meet-start notice state and trainer-phone lookups now go through authenticated domain APIs. Other scheduler jobs still read or update email-log, admin-setting, and cooldown records directly; those paths need the communications/operations owner contract. Specialist workers still read/write shared business collections and do not yet use per-step claims; there is not yet one enforced, versioned contract/event policy across every service.
5. A healthy container or `/health` response confirms process liveness. It does not prove end-to-end business flow, data isolation, resiliency, security, or cloud account access.
6. Finance approval orchestration and email intake now call authenticated PO and invoice service APIs for document reads and writes. PO/invoice handlers read trainer, requirement and lab-cost records through owner APIs and send invoice lifecycle updates to the requirements service. Email reply grounding now reads requirement, shortlist and trainer context through owner APIs; ToC data uses curriculum APIs, lab-cost request intake/review updates use lab-cost APIs, and recipient-safety checks plus WhatsApp group status updates use requirement/shortlist owner APIs. Other email workflows still directly access requirement and shortlist collections; production deployment and end-to-end finance verification are still required.
7. The extracted runtimes now have distinct image tags and deployment entries. Their Dockerfiles still package the broader core-api, trainer-service or intelligence-service source tree, and they still share business databases; code-module and data ownership remain coupled.

## Target ownership map

The following is the intended ownership map. Some domains already have separate runtime containers; source, database and caller ownership still needs to be migrated.

| Target service | Owns |
| --- | --- |
| Identity | Users, roles, sessions and access policy |
| Client requirements | Client organizations, inbound requests and requirement lifecycle |
| Trainer directory | Trainer identity, profile, resume evidence and availability |
| LinkedIn discovery | LinkedIn account session, rate limits, search execution and collected lead evidence; expose a narrow authenticated API to the matching/requirement workflows |
| Matching | Candidate evidence, match explanations and staff shortlist decisions |
| Learning | Courses, materials, assessments, submissions, grading jobs and records |
| Curriculum/ToC service | Course outlines, agenda versions and approval/publishing lifecycle |
| Lab-cost service | Cloud lab scope, pricing catalog, quote calculation, workbook request and quote lifecycle |
| Interview scheduling | Interview slots, meeting links and reminders |
| Communications | Email, inbox, WhatsApp/Teams delivery and message status |
| Purchase-order service | PO drafts, client PO records, approval state, supplier/reference details and PO audit history |
| Invoice service | Invoice generation, invoice records, delivery status, due dates and payment status |
| Commercial analysis service | Lab estimates, pricing analysis and finance approval orchestration across PO and invoice services |
| Travel | Authorized itinerary search, reservation records and itinerary sharing |
| Documents | Document storage, parsing and generated exports |
| AI/agent execution | Model calls and specialist-agent task execution, with business writes owned by domain services |
| Cloud validation | Read-only, per-learner AWS/Azure scope validation and evidence |
| Platform operations | Gateway, scheduler, observability, deployment and policy checks |

## Safe migration order

1. **LinkedIn boundary:** LinkedIn routes, session handling and collection worker now run in `linkedin-service`; existing `/api/v1/linkedin-leads/*` paths are kept through gateway routing. Keep account cookies in the dedicated persistent volume.
2. **LMS/assessment:** LMS routes and coding-job workers now run in `learning-service`; existing `/api/v1/trainers/learning-*` paths are kept through gateway routing. Move client-portal LMS reads behind versioned learning APIs before changing database ownership.
3. **Curriculum and lab-cost:** these paths now have separate runtimes and gateway upstreams. Move their source/build definitions into owned service folders, redirect remaining internal callers, and establish service-specific data ownership.
4. **PO and invoice:** these paths now have separate runtimes and gateway upstreams, including invoice-from-PO routing. Core pipeline/dashboard reads, requirement-triggered PO updates, and finance-approval PO/invoice operations use authenticated service APIs. Move remaining email workflow handoffs behind authenticated, idempotent APIs or events before changing database names.
5. **Other boundaries:** client requirements, interview scheduling and travel APIs now have separate runtimes. Scheduler requirement and shortlist operations use owner APIs for retries and interview notices; move scheduler email-log/setting ownership and remaining direct collection access behind explicit contracts.
6. **Enforce ownership:** give each domain a database/schema owner. Replace cross-service collection reads/writes with APIs or events, then migrate the collections and credentials.
7. **Harden contracts and operations:** add OpenAPI compatibility checks, idempotency, timeouts/retries, dead-letter handling, per-service SLO dashboards, trace propagation, security checks and restore drills.
8. **Prove the whole path:** run end-to-end flows through gateway, auth, service APIs, persistent storage, workers, notifications and browser-visible results. Report failures and unavailable integrations explicitly.
9. **Adopt per-step orchestration:** migrate each specialist worker to claim, execute and complete leased workflow steps; add authenticated approval callers and domain-specific task adapters before using the workflow-plan API as the sole workflow controller.

## Deployment and verification notes

- Build, deploy and health-check each service image independently; do not treat a merged commit as proof that the EC2 stack is updated.
- Verify deployment output and service-to-service routes after rollout. A gateway must not start against missing upstream services.
- Keep production credentials out of source control and learner submissions. Cloud validation must use short-lived, read-only, per-learner AWS role assumption with an external ID or equivalent Azure scoped identity.
- Check the assessment runner and Kubernetes verifier separately; they are not made live merely because the trainer API is healthy.
- Do not split a MongoDB database until all direct cross-service reads/writes for that domain are removed or explicitly mediated.

## LMS data ownership cutover

The learning service owns the `learning_*` collections and both LMS GridFS buckets. Core client-portal reads are now routed to internal, token-protected learning-service endpoints. The migration utility [`microservices/scripts/migrate_learning_database.py`](../microservices/scripts/migrate_learning_database.py) copies those collections and GridFS metadata/chunks, defaults to a read-only count report, upserts by `_id` with `--apply`, verifies collection counts, and never deletes source records.

To cut over production, schedule an LMS write pause, stop `core-api` and `learning-service`, set `LEARNING_SOURCE_DB` to the database currently holding LMS data and `LEARNING_SERVICE_MONGODB_DB_NAME=learning_service`, then run `docker compose run --rm --no-deps learning-service python /app/migrate_learning_database.py --apply`. Verify every source/target count in the output, keep the old database intact, and start `learning-service` and `core-api` with the new target database setting. If count verification fails, keep the old setting and investigate; do not delete or rename the source database. A production cutover has not been run from this workspace.
