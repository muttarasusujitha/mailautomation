# TrainerSync microservices architecture

## Current runnable stack

Use [`microservices/docker-compose.yml`](../microservices/docker-compose.yml) to run the current stack. The ten application services have separate apps and Docker build definitions under `microservices/services/`. `microservices/gateway/` provides the edge gateway. Services communicate over internal HTTP APIs and use shared MongoDB and Redis infrastructure.

| Service | Main responsibility |
| --- | --- |
| `auth-service` | Login, accounts, admin and session management |
| `core-api` | Requirements, client portal, pipeline, dashboard and core records |
| `trainer-service` | Trainer profiles, matching, shortlists, ToC and trainer workflow |
| `email-service` | Email, Gmail inbox, client conversations and email automation |
| `intelligence-service` | AI, lead discovery, classification and assistant functions |
| `notification-service` | WhatsApp and Microsoft Teams notifications |
| `document-service` | Resume parsing, PDFs and Excel documents |
| `scheduler-service` | Background jobs, reminders and scheduled tasks |
| `meet-bot-service` | Google Meet attendance and meeting automation |
| `agent-worker-service` | Role-scoped agent execution |

MongoDB and Redis are shared infrastructure, not application services. Auth identity data now has its own `trainersync_auth` database. The core and trainer services retrieve account data through a token-protected auth-service API instead of reading `auth_users` directly. Before deploying this version, pause auth writes and run `python scripts/migrate_auth_database.py` from the `microservices/` directory to copy existing auth records from the shared database.

The other domains still share the `trainersync` database. Their data ownership remains a staged migration; do not assign them separate database names until their cross-service collection reads and writes have moved behind APIs or events.

## Request and service flow

```text
Frontend / clients
        |
   Edge gateway
        |
        +----> Auth, Core API, Trainer, Email, Intelligence
        +----> Notification, Document, Scheduler, Meet Bot, Agent Worker
                         |
                  MongoDB + Redis
```

The gateway routes inbound requests. Services may call other services through their configured internal URLs. Long-running work is handled by scheduler/worker processes using Redis-backed queues.

## Legacy proxy prototype

The root `docker-compose.microservices.yml` is an earlier migration scaffold. Its domain containers are built from `services/domain-proxy` and forward requests to `legacy-backend`; those containers are not the current independent implementations. The `services/README.md` describes the difference between the two layouts.
