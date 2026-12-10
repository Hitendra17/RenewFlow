# RenewFlow architecture

## Components and boundaries

- **FastAPI API**: validated HTTP interface for policy, renewal, agent, customer, and admin operations. It does not execute long waits in request handlers.
- **Azure SQL business store**: authoritative customer, policy, offer, payment, task, event, and audit records. Migrations are managed by Alembic.
- **Renewal scheduler**: finds policies in configurable renewal windows and starts one workflow per policy cycle using a stable workflow ID. A unique `(policy_id, renewal_cycle)` key makes duplicate creation fail safely.
- **Temporal**: durable execution history and timers. Temporal persistence is separate from Azure SQL and should be provided by Temporal Cloud or a supported Temporal Server persistence backend.
- **Temporal worker**: runs deterministic workflow code and retryable Activities that perform database or provider I/O.
- **Notification and payment adapters**: interfaces with local mock implementations and Azure Communication Services/payment provider adapters.
- **React portal**: administrator, agent and customer workspaces consume the versioned API; they do not connect directly to either database.
- **Azure Container Apps**: hosts the API, worker, renewal scheduler and frontend as separate containers. Azure SQL stores business records; Temporal Cloud stores workflow history.
- **Azure Key Vault and managed identity**: supplies runtime database/auth/Temporal credentials and private ACR image pulls without embedding secret values in deployment files.
- **Azure Monitor / Application Insights**: receives structured container logs, request traces and SQL dependency spans.
- **Advanced analytics**: transparent rules produce advisory renewal risk/retention recommendations; stored explanations and human review records keep prediction separate from business decisions.

```mermaid
flowchart LR
  Portal[React portals] --> API[FastAPI API]
  Scheduler[Renewal scheduler] --> Temporal[Temporal service]
  API --> SQL[(Azure SQL business data)]
  API --> Temporal
  Temporal --> Worker[Temporal worker]
  Worker --> SQL
  Worker --> Notify[Notification adapter]
  Worker --> Pay[Payment adapter]
  Worker --> Blob[Azure Blob policy documents]
  API --> Obs[Azure Monitor / App Insights]
  Worker --> Obs
```

## Renewal state machine

Expected business states are `PENDING → OFFERED → ACCEPTED → RENEWED`, with alternative terminal outcomes `DECLINED`, `LAPSED`, `CANCELLED`, `EXPIRED`, or `ESCALATED`; underwriting or agent intervention uses `MANUAL_REVIEW`. Transition validation belongs in a domain service and is persisted transactionally with a renewal event. An accepted response alone never means a policy is renewed: payment must be verified and the policy update/document generation must finish. A timeout from a payment provider is an unknown outcome until reconciliation confirms its final state.

## API surface (foundation)

- `GET /health/live`
- `GET /api/v1/policies?status=ACTIVE`
- `GET /api/v1/policies/{policy_id}`
- `GET /api/v1/renewals?status=PENDING`
- `GET /api/v1/renewals/{renewal_id}`
- `GET /api/v1/admin/dashboard`

The target contract adds authenticated create/update policies, customer decision, payment, task resolution, renewal metrics, and workflow operations. Customer routes signal a workflow through the server after checking ownership and deadline; they never accept arbitrary workflow IDs.

## Repository structure

```text
backend/app/{api,core,db,models,schemas,services,workflows,activities,temporal}
backend/migrations/                 Alembic revision history
backend/tests/                      test suite added with behavior phases
frontend/src/                       React portal (Phase 6)
infrastructure/azure/               SQL schema, synthetic seed, Bicep and deploy scripts
docs/                               architecture and operations
```

## Roadmap

1–7. Foundation, domain database, Temporal renewal engine, notifications, payments, frontend, reliability and observability are implemented.
8. Azure deployment: Container Apps, Key Vault, managed identity, Azure SQL, Temporal Cloud, Application Insights and deployment automation.
9. Advanced insurance analytics: explainable advisory risk scoring, human-reviewed retention offers, portfolio/workflow dashboards, and agent task prioritization.

## Decisions and risks

- Use Temporal Cloud or a supported Temporal persistence backend. Azure SQL is not Temporal persistence.
- Workflow code must remain deterministic; SQL, messaging, payments, and document calls belong in Activities.
- Stable workflow IDs and database uniqueness constraints cooperate to prevent duplicate cycles; database writes and workflow starts need an outbox/reconciliation pattern before production scale.
- Payment provider timeouts require status lookup before charge retry to avoid double billing.
- The API has server-side bearer authentication, role controls, audit records and operational telemetry. The Phase 6 frontend login is still a local demo selector; keep it off public customer traffic until connected to the authentication endpoints.
- Retention notices, policy terms, consent, and data retention need review against applicable insurer rules before production use.
