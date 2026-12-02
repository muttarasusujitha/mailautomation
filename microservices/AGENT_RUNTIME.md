# Agent runtime

Core API runs the role workflows from the scheduler every five minutes. Each
workflow observes stored application records, creates a structured decision,
and may call only a tool listed for that role by
`GET /api/v1/agent-orchestrator/tools`.

Run every enabled role with `POST /api/v1/agent-orchestrator/run`, or run one
role independently with `POST /api/v1/agent-orchestrator/agents/{agent_role}/run`.
The single-role route validates the role name and executes only that role's
decisions; both routes support the same `limit` and `dry_run` query parameters.

## Runtime guarantees

- `POST /api/v1/agent-orchestrator/run?dry_run=true` previews candidate actions
  and does not claim decisions or mutate workflow records.
- Non-preview tool execution uses an atomic decision claim. Results are stored
  in `agent_decisions.action_execution`; failed actions can be retried by a
  later scheduler run without duplicate claims.
- The tool/action map is explicit in `agent_orchestrator.py`. A role cannot
  execute another role's tool.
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
