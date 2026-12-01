# Microservices workspace

The active system layout is:

- `gateway/`: Nginx API gateway and routing configuration.
- `services/`: independently built backend services. Each service owns its application, tests, Dockerfile, dependencies, and `.env.example`.
- `shared/`: small Python modules used across services.
- `scripts/`: maintained operational and data migration scripts.
- `tools/`: developer utilities; `manual/` contains older one-off request and debug scripts.
- `docs/`: architecture, workflow, migration, and storage guides.
- `artifacts/legacy/`: saved logs, generated API snapshots, sample responses, and PDFs. Runtime code does not load these files.
- `docker-compose.yml`: local backend stack.

The React user interface lives alongside this folder in the repository root at `frontend/`. It is a separately deployable web client, not a backend service.

Start the backend from the repository root with `docker compose -f microservices/docker-compose.yml up -d`.
