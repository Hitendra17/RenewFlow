# Policy renewal workflow

Each workflow is scoped to one renewal cycle and uses a stable ID such as `renewal/{renewal_id}`. The scheduler and API persist the business renewal first, then start the workflow idempotently. The engine now validates eligibility, creates a deterministic initial offer, queues idempotent notices, schedules durable reminders through Temporal timers, accepts customer and agent signals, and records progress through workflow queries. Actual payment, document issuance, and the renewal policy update remain for their designated later phases.

```mermaid
sequenceDiagram
  participant S as Renewal scheduler
  participant T as Temporal
  participant W as PolicyRenewalWorkflow
  participant A as Activities
  participant DB as Azure SQL
  participant C as Customer / API
  S->>T: Start workflow (renewal-{policy_id}-{cycle})
  T->>W: Execute renewal workflow
  W->>A: Validate eligibility and generate offer
  W->>A: Queue initial notice
  W->>A: Record WORKFLOW_STARTED
  A->>DB: Append renewal event
  C->>T: Signal customer decision (authorized API)
  W->>W: Store signal in workflow state
  W->>A: Queue reminder at durable timer boundaries
  W->>A: Persist validated decision
  A->>DB: Update renewal + append event
  W-->>T: Return business outcome
  Note over W,T: If no signal before timer, record timeout and escalate
```

Signals are durable workflow input, while workflow queries expose read-only workflow state. Signal handling only updates in-memory workflow state; Activities perform persistence. A duplicate signal is ignored after the first decision. Workflow histories should be bounded; if future workflows gain unbounded communication histories, use Continue-As-New after carrying forward the relevant state. Deploy workflow changes with Temporal's versioning/worker deployment strategy and preserve compatibility with in-flight histories.

## Workflow start and deduplication

The renewal scheduler materializes a renewal row for each active policy entering the configurable `RENEWAL_WINDOW_DAYS` window, then starts each open cycle. `renewal-{policy_id}-{cycle_number}` is the stable Temporal workflow ID. The unique `(policy_id, renewal_cycle)` constraint and deterministic workflow ID jointly prevent duplicate cycles and executions. The scheduler can safely retry scans; completed renewal periods are not re-created unless the policy's expiry changes.

Activity writes use stable `event_key` or notice idempotency keys with unique database indexes. This allows Temporal's at-least-once Activity retries without duplicate business events, reminders, or open agent tasks. Customer decisions are first-signal-wins in workflow state and persisted as a decision event. Workflow history is Temporal-owned; the relational event table remains the business audit timeline.

Local validation includes time-skipping workflow tests for acceptance, duplicate signals, reminder timing, timeout escalation, and an Activity retry after a transient failure. The tests require Temporal's test server binary; they are skipped only when the local Temporal test server cannot be downloaded or started.
