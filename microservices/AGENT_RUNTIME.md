# Agent runtime

The scheduler dispatches each role to its own independently deployable worker
service every five minutes. Each worker observes only its role's source records,
creates a structured decision, and may call only a tool listed for that role by
`GET /api/v1/agent-orchestrator/tools`.

The stack deploys ten role-specific worker containers from the shared
`agent-worker-service` image. Each container receives one `AGENT_ROLE`, has its
own health check and service URL, and rejects execution requests for another
role. Scale or deploy a role service separately in Compose or the deployment
environment. The scheduler uses the internal service token when dispatching.
Workers share the decision schema and guarded action runtime; trainer matching
calls the Core API requirements capability for shortlist refreshes.
The shared runtime source is `shared/agent_runtime.py`; Core API keeps a thin
compatibility router for agent administration.

Core API retains the role and decision administration endpoints. Run endpoints
are exposed only by the role-specific worker services.

## Runtime guarantees

- `POST /api/v1/agent-orchestrator/run?dry_run=true` previews candidate actions
  and does not claim decisions or mutate workflow records.
- Non-preview tool execution uses an atomic decision claim. Results are stored
  in `agent_decisions.action_execution`; failed actions can be retried by a
  later scheduler run without duplicate claims.
- The tool/action map is explicit in `agent_orchestrator.py`. A role cannot
  execute another role's tool, and each worker is locked to its configured role.
- Payment, payout, refund, and fund-transfer actions stop at
  `pending_payment_approval`. No payment tool executes a money movement.
- Travel coordination can create Amadeus sandbox flight and hotel reservations
  using synthetic test data after recorded client authorization. Booking calls
  fail closed unless the exact Amadeus test host is configured. Live booking
  dispatch, payment, and ticket purchases are disabled. Production booking
  requires a separate production adapter plus supplier, consolidator, and
  compliant payment access.
- Resume planning is read-only. Resume-to-trainer profile writes occur only
  after a non-preview tool execution, and existing rejected profiles remain
  excluded.

## The 10 agent roles and their handoffs

Each worker picks up eligible records on its own schedule. Several workers can read the same record for different purposes. For example, when a client requests Python training but gives no duration, Client Requirement records the missing duration. Outreach reads the same email and prepares a clarification plan for the existing email workflow.

1. **Client Requirement** (`client_requirement_agent`) checks the technology, duration, and budget extracted from a client email. It saves the missing fields and its assessment on the email under `agent_requirement_assessment`.
2. **Trainer Matching** (`trainer_matching_agent`) reads the requirement and its shortlist. It ranks eligible trainers by match score and records the ranking in its decision. If no eligible trainer remains, it asks Core API to refresh the shortlist.
3. **Outreach** (`outreach_agent`) uses the client email to decide whether to clarify missing details or continue outreach. It saves `agent_outreach_plan` on the thread record. The email workflow handles delivery.
4. **Commercial** (`commercial_agent`) checks the budget and training dates on a requirement. It returns a cost breakdown in the decision result when it can calculate one. If the budget or dates are missing, it records those gaps on the requirement for follow-up.
5. **Interview Scheduling** (`interview_scheduling_agent`) picks up a scheduled interview from the email log when it has a future start time and a Google Meet link. It queues the scheduler task that sends notices when meetings are due.
6. **Exception Review** (`exception_review_agent`) picks up another worker's failed decision. It records the failed role and tool on the original decision and marks it as eligible for a scheduler retry.
7. **Curriculum Quality** (`curriculum_toc_agent`) checks a generated course outline against the requested number of days. It flags days with more than six topics or more than 120 words across the topics, and saves the findings on the outline under `agent_quality_audit`.
8. **Resume Evidence** (`resume_evidence_agent`) uses extracted resume data to update trainer records. It also checks pending trainer registrations and can activate a complete application, making the trainer available for matching.
9. **Travel Logistics** (`travel_logistics_agent`) reads an open booking task and stored supplier quotes. It writes required items, missing details, and quote counts to `agent_logistics`; the booking API can create sandbox flight or hotel reservations with synthetic data, while production purchases are blocked.
10. **Payment Control** (`payment_control_agent`) picks up travel tasks awaiting finance approval. It records the requested items and lowest available flight quote, when present, in a decision marked `pending_payment_approval`. Finance owns the decision to authorize spending.

The worker actions and record updates are defined in the [shared agent runtime](shared/agent_runtime.py). The [Compose configuration](docker-compose.yml) assigns each worker its role.
