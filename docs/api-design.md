# RenewFlow API — Phase 2

All routes use `/api/v1`. Payloads are validated with Pydantic before a service is called. List endpoints support `offset` and `limit` (maximum 200). Business data routes are not authenticated yet; keep this foundation on trusted development networks.

## Customers

- `POST /customers` — create a customer (201)
- `GET /customers` — list customers
- `GET /customers/{customer_id}` — fetch one customer
- `PUT|PATCH /customers/{customer_id}` — update provided customer fields
- `DELETE /customers/{customer_id}` — delete only if no policy is attached

Customer email must be syntactically valid and unique. Preferences accept one or more of `email`, `sms`, `phone`, and `postal`.

## Policies

- `POST /policies` — create a policy (201)
- `GET /policies?status=ACTIVE&customer_id=...` — list/filter policies
- `GET /policies/{policy_id}` — fetch one policy
- `PUT|PATCH /policies/{policy_id}` — update provided fields
- `DELETE /policies/{policy_id}` — delete only if no renewal history is attached

Policy numbers are unique; the customer must already exist; coverage and premium must be positive; expiry must be after inception. Supported product types: `HEALTH`, `MOTOR`, `LIFE`, `HOME`, and `TRAVEL`. Policy states: `ACTIVE`, `CANCELLED`, `EXPIRED`, and `UNDER_REVIEW`.

## Responses and transactions

- `404`: missing customer, policy, or referenced customer.
- `409`: duplicate email/policy number or deletion blocked by dependent business history.
- `422`: invalid payload, unsupported enum, invalid dates, or empty update.

Writes and corresponding audit-log entries are committed in one SQLAlchemy transaction. Unique constraints provide a final concurrency guard for duplicate creates. Integrity errors are rolled back and reported as conflicts.

## Workflow controls (Phase 3)

- `POST /renewals/{renewal_id}/start` — start or reconnect to the deterministic workflow for that renewal cycle (202)
- `POST /renewals/{renewal_id}/decision` — signal `ACCEPT`, `DECLINE`, `REQUEST_MODIFICATION`, or `REQUEST_AGENT_CALLBACK` (202)
- `POST /renewals/{renewal_id}/agent-outcome` — signal a `REVISED_OFFER`, `CUSTOMER_ACCEPTED`, `CUSTOMER_DECLINED`, or `MANUAL_REVIEW` outcome (202)
- `GET /renewals/{renewal_id}/workflow` — query current workflow status and progress
- `GET /renewals/{renewal_id}/notices` — notification attempts, statuses, provider references, and sanitized failures

The customer decision signal has first-decision-wins semantics. The response window uses durable Temporal timers; reminder notices are persisted as queued records by idempotent Activities. Email/SMS delivery is implemented by provider-backed notification Activities. Payment is not performed in this phase; accepted renewals stop at `ACCEPTED_AWAITING_PAYMENT`.


## Payments (Phase 5)

- `POST /payments` with `{"renewal_id":"..."}` — signal an accepted renewal workflow to begin its idempotent payment attempt (202). Repeated calls use the same server-derived payment idempotency key.
- `GET /payments/{payment_id}` — return payment status, verification count/time, reference, and sanitized error details.

The demo does not accept payment card fields. A production gateway will need a tokenized payment-method reference managed by the payment provider/vault; raw card and CVV values must never be sent to RenewFlow.
