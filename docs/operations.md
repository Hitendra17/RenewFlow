# Operations, authentication and observability

This guide describes the local Phase 7 operational controls. Production hosting, Azure identity, secret delivery and telemetry collector provisioning are part of Phase 8.

## Authentication and role access

`AUTH_REQUIRED` defaults to `false` for `APP_ENV=development` and `test`; it defaults to `true` in other environments. Production refuses to start with authentication disabled. When enabled, `AUTH_TOKEN_SECRET` must be a private value at least 32 characters long. Set `AUTH_TOKEN_TTL_MINUTES` to the desired access-token lifetime (default 30 minutes). The API stores scrypt password hashes and issues signed bearer tokens; it never returns password hashes. User roles are loaded from the database for each request so role changes and account deactivation take effect without waiting for the token to expire.

The login endpoint is `POST /api/v1/auth/login`; send `{"email":"...","password":"..."}`. The response contains an `access_token` and user role. Pass it as `Authorization: Bearer <access_token>`. `GET /api/v1/auth/me` returns the current account. `POST /api/v1/auth/users` creates an account and requires an administrator. Customer users must link to one customer record; customer renewal reads and decisions are checked against that record. Administrator and agent operations are constrained by route role rules and agent task assignment.

Create the first administrator after migration using secure environment injection, for example in a local shell:

```sh
cd backend
AUTH_BOOTSTRAP_EMAIL=admin@example.test AUTH_BOOTSTRAP_PASSWORD='use-a-unique-password-of-12-or-more-characters' .venv/bin/python -m app.infrastructure.auth_bootstrap
```

For Compose, pass the two `AUTH_BOOTSTRAP_*` variables into a one-off `docker compose exec` command using your secret manager or shell environment. Do not put a real password in `.env.example`, source control, logs, or shell history. In development, unauthenticated access is deliberately convenient; it is not appropriate for a network exposed environment.

The Phase 6 React screen still has a demonstration role selector and does not yet exchange credentials for API bearer tokens. The server authorization is enforced when enabled, so use the API directly for authenticated access until the frontend login flow is completed.

## Health probes and incident triage

- `GET /health/live` checks that the API process responds. It does not depend on downstream systems.
- `GET /health/ready` runs a lightweight SQL query and returns 503 if the business database cannot be reached.
- `GET /health/temporal` checks Temporal service health and returns 503 if the client cannot connect.
- `GET /metrics` exposes Prometheus HTTP request counts and latency histograms. When authentication is enabled, it requires an administrator bearer token.

For a database outage, check the database endpoint/credentials and connection limits first; readiness logs the exception and intentionally returns a generic response. For a Temporal outage, check the Temporal address and server health; API liveness may remain healthy while Temporal readiness fails. The API uses bounded timeouts on its Temporal probe.

When an API error is reported, capture its `X-Correlation-ID` response header. JSON logs include that ID, method, route, status and duration. Unhandled exceptions are logged with traceback, while the client receives a generic 500 body with the correlation ID. Do not log bearer tokens, passwords, payment data or full customer payloads.

## Metrics and traces

The Prometheus endpoint exports `renewflow_http_requests_total` (method, route and status) and `renewflow_http_request_duration_seconds` (method and route). These support request-volume, error-rate and latency dashboards. Route labels use FastAPI route templates to avoid per-customer cardinality.

Set `SENTRY_DSN` to enable external exception reporting; without it the SDK is not initialized and errors remain in structured application logs. `SENTRY_TRACES_SAMPLE_RATE` defaults to `0.0`; use a small production sample rate if Sentry tracing is wanted. `send_default_pii` is disabled. Review the Sentry project's privacy controls and retention before sending production errors. Sentry's FastAPI integration is initialized at API startup and the generic 500 handler explicitly reports unhandled exceptions.

Set `OTEL_ENABLED=true` to instrument FastAPI requests and SQLAlchemy database calls. Set `OTEL_EXPORTER_OTLP_ENDPOINT` to an OTLP/HTTP traces endpoint to export spans to a collector. If the endpoint is empty, instrumentation runs without an exporter. Liveness, readiness and metrics routes are excluded from traces. Keep collector credentials and endpoints in the deployment secret/configuration system.

## Local reliability checks

From `backend/`, run `ruff check app migrations tests`, `ruff format --check app migrations tests`, and `pytest -q`. The live worker recovery test uses the local Temporal server and runs with:

```sh
RUN_TEMPORAL_LIVE_TESTS=1 TEMPORAL_ADDRESS=localhost:7233 .venv/bin/pytest -q tests/test_temporal_recovery_live.py
```

Migration smoke checks should use a fresh local SQLite URL so they do not share the development database:

```sh
DATABASE_URL=sqlite+aiosqlite:////private/tmp/renewflow-migration-check.db .venv/bin/alembic upgrade head
DATABASE_URL=sqlite+aiosqlite:////private/tmp/renewflow-migration-check.db .venv/bin/alembic current
```

