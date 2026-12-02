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
- Travel coordination stores requirements and quote summaries. It does not
  reserve flights, hotels, or charge a payment method; those supplier APIs are
  not configured in this deployment.
- Resume planning is read-only. Resume-to-trainer profile writes occur only
  after a non-preview tool execution, and existing rejected profiles remain
  excluded.

## Current autonomous tools

| Role | Tool actions |
| --- | --- |
| Client requirement | Persist missing fields and requirement-completeness findings |
| Trainer matching | Refresh a shortlist when empty; rank existing eligible matches |
| Outreach | Persist a contextual clarification or follow-up plan from the stored thread |
| Commercial | Calculate a summary or persist missing commercial inputs |
| Interview scheduling | Queue the due-only reminder task |
| Exception handling | Record retryable tool failures for automatic scheduler retry |
| ToC quality | Persist duration and day-density audit findings |
| Resume evidence | Materialize extracted evidence; activate complete trainer applications |
| Travel logistics | Persist required items, missing details, and quote count |
| Payment control | Create a payment approval gate only |

Other roles record structured findings for the existing email and requirement
workflows to consume. AI wording is optional and is not allowed to expand the
tool permissions or bypass deterministic business rules.
