# RenewFlow implementation checklist

## Phase 1 — Project Foundation and Infrastructure

- [x] Python 3.12+ FastAPI project configuration and dependency management
- [x] Shared application container image for API and Temporal worker
- [x] Docker Compose Temporal development server, API, and worker
- [x] SQLite local database and Azure SQL connection URL configuration
- [x] Environment-based configuration and ignored local secrets
- [x] JSON structured logs and correlation ID middleware
- [x] Liveness and database readiness endpoints
- [x] Ruff lint/format checks and GitHub Actions CI workflow
- [x] Local setup and Azure SQL developer documentation
- [x] Backend lint, initial API test, and SQLite migration validation
- [x] Verify container startup, health checks, and frontend/API/Temporal worker connectivity with Docker Compose

## Phase 2 — Insurance Domain and Database Layer

- [x] Nine SQLAlchemy business entities with relationships and uniqueness/index constraints
- [x] Alembic migration for database-level business checks, portable to SQLite batch migrations
- [x] Customer and policy repositories and domain services
- [x] Customer and policy create/list/read/update/delete endpoints
- [x] Pydantic input validation, conflict handling, transaction boundaries, audit writes
- [x] Synthetic deterministic seed command covering customers, policies, renewals, offers, notices, payments, tasks, events and audit
- [x] API integration tests for CRUD, validation, conflict and delete protection
- [x] Local SQLite migration and idempotent seed run
- [ ] Azure SQL migration execution (requires a provisioned Azure SQL database/ODBC runtime)

## Phase 3 — Core Temporal Renewal Engine

- [x] Renewal-window scheduler materializes cycles and starts open renewals
- [x] Stable `renewal-{policy_id}-{cycle_number}` workflow IDs
- [x] Eligibility validation and deterministic offer generation
- [x] Durable notification reminder timers and response deadline escalation
- [x] Customer decision and agent outcome signals; workflow status/progress query
- [x] Accept, decline, modification, callback, and no-response branches
- [x] Retry policies, activity timeouts, stable idempotency keys, and event history
- [x] Phase 3 migrations for idempotent renewal events and agent task creation
- [x] Register Temporal Activities with the worker so it starts and polls the task queue
- [x] Temporal time-skipping tests for decisions, duplicate signals, reminders/deadlines, retries and escalation
- [ ] Execute Temporal tests in an environment with its test server runtime available (attempted locally; Temporal test server fetch/start failed due environment network/runtime access)
- [ ] Run worker restart recovery against a live Temporal server (Docker daemon unavailable in this workspace)

## Phase 6 — RenewFlow Frontend

- [x] React + TypeScript + Vite + Tailwind application scaffold and Docker image
- [x] Administrator overview, customer directory, customer creation, and policy management/creation
- [x] Renewal operations list and inspect drawer with workflow progress and notice history
- [x] Customer portal with policy and renewal actions, response signals, and payment request
- [x] Agent task queue with resolution and escalation connected to the workflow signal API
- [x] Payment history and workflow monitor connected to API data
- [x] Admin renewal metrics, workflow, payment, and agent-task list APIs with integration coverage
- [x] Loading, API error, empty, search, and success feedback states
- [x] Development role selector clearly identified as UI-only (no backend authentication/RBAC)
- [x] Compose frontend service and frontend developer documentation
- [x] Production frontend type-check/build and browser smoke check of administrator and agent workspaces
- [ ] Full browser customer decision-to-payment journey (API/workflow/payment layers are covered by backend tests; browser smoke avoided submitting renewal or payment decisions)

## Phase 7 — Reliability, Testing and Observability

- [x] Reliability review across API, database, Temporal, notification and payment paths
- [x] Authenticated API login, current-user and admin account provisioning endpoints
- [x] Server-side administrator, agent and customer role checks and customer renewal ownership checks
- [x] Authentication and authorization integration coverage
- [x] Stable initial migration boundary and safe authentication migration for fresh and existing local databases
- [x] Database and Temporal readiness probes, liveness, correlation IDs and generic correlated error responses
- [x] Structured JSON request/error logs with method, route, response status and duration
- [x] Prometheus request counters/latency histograms with admin-protected metrics endpoint
- [x] Optional OpenTelemetry FastAPI and SQLAlchemy instrumentation with OTLP export configuration
- [x] Opt-in external Sentry exception reporting with PII disabled and configurable tracing sample rate
- [x] Database outage, provider failure/retry, duplicate request/signal, payment reconciliation and workflow timer tests
- [x] Live Temporal worker shutdown/restart recovery check against the local development server
- [x] Operations and security runbook for account bootstrap, health probes, tracing, metrics and incident triage
- [ ] Production rollout verification with Azure SQL, external telemetry collector and production identity/secrets (Phase 8 prerequisite)

## Phase 8 — Azure Cloud Deployment

- [x] Azure SQL schema, encrypted connection URL, and dedicated runtime/migration principal guidance
- [x] Azure Container Registry and Container Apps Bicep infrastructure
- [x] API, worker, scheduler, frontend and one-off Alembic migration job definitions
- [x] Key Vault references using a user-assigned managed identity; ACR pull uses `AcrPull`
- [x] Azure SQL TLS 1.2 and firewall restrictions to Container Apps egress plus an operator IP
- [x] HTTPS-only Container Apps ingress, Azure Monitor logs and Application Insights OpenTelemetry
- [x] Temporal Cloud API-key/TLS configuration in API, worker and scheduler clients
- [x] ODBC Driver 18 image build option for Azure SQL
- [x] Two-stage Azure deployment script and GitHub Actions OIDC deployment workflow
- [x] Deployment runbook, secret setup, SQL user permissions, migration steps, health checks and cost estimate
- [ ] Provision Azure resources and verify the deployed service (Azure CLI/subscription credentials are not available in this workspace)
- [ ] Connect the React web login to bearer authentication before enabling public customer traffic

## Phase 4 — Notification and Customer Interaction

- [x] Shared async provider abstraction with local email/SMS mocks and failure injection
- [x] Azure Communication Services email/SMS adapters behind provider interface (optional SDK extra)
- [x] Workflow notice Activities deliver selected channels and persist attempt/state/provider reference
- [x] Notification delivery statuses, retries, renewal event and audit history
- [x] Customer response API forwards validated decisions to Temporal signals
- [x] Notification history API and operational documentation
- [x] Activity tests cover successful delivery, failure/retry and duplicate suppression
- [ ] End-to-end live Temporal customer-to-workflow validation (blocked locally by Temporal test server download and Docker socket access)


## Phase 5 — Payment Processing and Financial Reliability

- [x] Mock gateway with idempotency, decline, pending, delayed success and uncertain timeout scenarios
- [x] Customer payment request signal and payment status API
- [x] Payment initiation and verification/reconciliation Activities
- [x] Duplicate charge protection through stable renewal payment idempotency key
- [x] Policy/renewal confirmation only after verified gateway success
- [x] Unknown outcomes remain unknown and route to manual payment reconciliation
- [x] Payment attempt and audit history; no raw card or CVV fields
- [x] Tests cover duplicate requests, double-initiation, declines, delayed responses and timeouts
- [ ] Execute Temporal payment workflow test against time-skipping server (blocked by test server download in this environment)
- [ ] Run full live customer-to-gateway lifecycle with Temporal server (Docker socket unavailable here)

## Phase 9 — Advanced Insurance Automation

- [x] Explainable renewal risk/churn triage with transparent rules, reason factors, and explicit uncalibrated-score labeling
- [x] Premium-change analysis and capped retention adjustment suggestion, kept separate from policy decisions
- [x] Persisted recommendation snapshots, idempotent scoring, human approve/modify/reject flow, and reviewer audit/event history
- [x] Portfolio retention analytics and Temporal renewal completion performance summaries
- [x] Agent task prioritization with reason codes and no automatic task assignment
- [x] Admin/agent insights dashboard connected to analytics APIs with review actions and empty/loading/error states
- [x] Migration, API integration tests, frontend build, and advanced analytics documentation
