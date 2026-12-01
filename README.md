# TrainerSync

TrainerSync is a monorepo containing a React web client and independently packaged FastAPI backend services.

## Project layout

```text
frontend/                         React web client (Vite)
  src/                            Pages, components, and browser utilities
  Dockerfile                      Production frontend image
  .env.example                    Frontend build and OAuth settings
microservices/
  gateway/                        API gateway and routing
  services/                       Backend services, each with its own app, tests, dependencies, Dockerfile, and .env.example
  shared/                         Shared Python modules
  scripts/                        Maintained operations and migration scripts
  tools/                          Developer utilities and manual scripts
  docs/                           Architecture, workflow, and storage guides
  artifacts/legacy/               Saved logs, API snapshots, and generated samples
  docker-compose.yml              Backend service stack
  .env.example                    Shared backend configuration template
docs/                             Repository level documentation index
artifacts/legacy/                 Older root-level reports and generated files
tools/legacy/                     Older root-level one-off scripts
```

The frontend is a separate web application and container. It is not a backend microservice. The backend microservices are under `microservices/services/` and are routed through `microservices/gateway/`.

## Run locally

1. Copy `microservices/.env.example` to `microservices/.env` and set shared values.
2. Copy each needed `microservices/services/<service>/.env.example` to that service's `.env` and set service-specific values.
3. Start backend services from the repository root:

   ```powershell
   docker compose -f microservices/docker-compose.yml up -d
   ```

4. Start the frontend from `frontend/`:

   ```powershell
   npm install
   npm run dev
   ```

   Configure frontend-specific settings in `frontend/.env` using `frontend/.env.example` as a template.

## Storage

TOC curriculum data is read from S3. New original resume uploads are also stored in S3; MongoDB keeps profile metadata and extracted text. See [microservices storage notes](microservices/docs/DATA_STORAGE.md).

## Documentation

See the repository [documentation index](docs/README.md) and [microservices documentation index](microservices/docs/README.md).

## Separate working copies

`alarm-release/`, `client-payment-hotfix/`, `github-main/`, `toc-fix-worktree/`, and folders under `tmp/` are separate Git worktrees or task checkouts. `mailautomation/` is an older project checkout. They stay separate because each can contain its own branch history and edits; the active application is the `frontend/` plus `microservices/` tree above.
