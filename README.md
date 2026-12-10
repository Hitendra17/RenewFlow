# RenewFlow

RenewFlow is an insurance renewal operations platform built around durable Temporal workflows and a relational business database. It includes a React, TypeScript, Vite and Tailwind web application, plus FastAPI bearer-token authentication and server-side role checks. In local development authentication defaults off so the demo role selector works; production configuration requires authentication. See [operations and security](docs/operations.md) before enabling authenticated deployments.

## Local development

Requirements: Python 3.12+ and Docker Compose v2 (Docker is needed for the full local stack). To run the services in containers:

```sh
cp .env.example .env
docker compose up --build
```

The stack exposes the web app at `http://localhost:5173`, FastAPI docs at `http://localhost:8000/docs`, liveness at `http://localhost:8000/health/live`, database readiness at `http://localhost:8000/health/ready`, Temporal readiness at `http://localhost:8000/health/temporal`, Temporal gRPC at `localhost:7233`, and Temporal Web UI at `http://localhost:8080`. Compose uses a named volume for the local SQLite business database. Temporal's development server is for local development, not production persistence.

The frontend image is a static Nginx build. Its API address is set at image build time through `VITE_API_BASE_URL` (default `http://localhost:8000/api/v1`), which must be reachable from the user's browser.

To run API and worker directly on the host while Temporal runs in Docker:

```sh
cp .env.example .env
docker compose up -d temporal
cd backend
python3.12 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
alembic upgrade head
uvicorn app.main:app --reload
```

For standalone frontend development, in another terminal run `cd frontend && npm install && npm run dev`; Vite serves the UI on port 5173 and the browser connects to `http://localhost:8000/api/v1`. Set `VITE_API_BASE_URL` before starting Vite to use a different API address.

Seed synthetic customer, policy, renewal, offer, notice, payment, agent task, event and audit rows with `python -m app.infrastructure.seed` after migration. It is safe to run repeatedly. The demo contacts use reserved `.test` email addresses.

The Temporal worker and renewal scheduler run in Compose. For host-based development, run the worker in one shell and `python -m app.scheduler` in another, using the same virtual environment: `cd backend && .venv/bin/python -m app.temporal.worker`. For tests and quality checks, run from `backend/`:

```sh
pytest
ruff check app migrations tests
ruff format --check app migrations tests
alembic upgrade head
```

The suite covers API authorization, database outages, notification failures, payment reconciliation, workflow timers/signals/retries, metrics and error correlation. To run worker restart recovery against a running local Temporal server, set `RUN_TEMPORAL_LIVE_TESTS=1 TEMPORAL_ADDRESS=localhost:7233` when invoking `pytest tests/test_temporal_recovery_live.py`.

## Configuration and Azure SQL

Settings are read from environment variables (and `.env` for local development). Never commit `.env`. `DATABASE_URL` defaults to SQLite and can be changed to `mssql+aioodbc` for Azure SQL. See [Azure SQL setup](docs/azure-sql-setup.md) for provisioning, ODBC Driver 18, migrations, synthetic seed records, and managed secret guidance. Azure SQL is the business database only; Temporal workflow history belongs to Temporal Cloud or a separately supported Temporal persistence backend.

## Architecture and project status

- [Architecture and roadmap](docs/architecture.md)
- [Workflow design](docs/workflow-design.md)
- [Database design](docs/database-design.md)
- [API contract](docs/api-design.md)
- [Notification setup and behavior](docs/notifications.md)
- [Payment processing](docs/payments.md)
- [Operations, authentication and observability](docs/operations.md)
- [Frontend developer setup](docs/frontend.md)
- [Azure SQL setup](docs/azure-sql-setup.md)
- [Azure deployment runbook](docs/azure-deployment.md)
- [Advanced analytics and human review](docs/advanced-analytics.md)
- [Implementation checklist](docs/implementation-checklist.md)

CI is configured in `.github/workflows/ci.yml` to install the backend, run Ruff lint/format checks, execute tests, and apply the Alembic migration against SQLite.
