# Payment processing and reconciliation

The local gateway contract lives in `app.integrations.payments.gateway`. Its mock supports success, decline, pending, delayed success, timeout after remote acceptance, and an unknown outcome. No card number, CVV, or payment credential is sent to or stored by RenewFlow. The demo gateway assumes a gateway-managed test payment source; a real gateway adapter must use an opaque, provider-issued payment-method reference or hosted checkout flow.

## Customer flow

1. The customer accepts the renewal. The workflow records `ACCEPTED` and waits for an explicit payment request.
2. `POST /api/v1/payments` signals the accepted workflow. The server derives a stable key `renewal:{renewal_id}:premium:v1`, so repeated requests cannot create a second charge.
3. A Temporal Activity creates/reuses one `Payment` row and calls the gateway with that idempotency key.
4. The workflow always verifies a reported success before calling `confirm_renewal_after_payment`. Only that confirmation Activity advances policy dates/premium and marks the renewal `RENEWED`.
5. A declined payment or unresolved result creates a payment review agent task and marks the renewal `MANUAL_REVIEW`. `UNKNOWN` is never treated as declined or successful.

Pending/unknown outcomes are checked at configurable intervals (`PAYMENT_RECONCILIATION_INTERVAL_SECONDS`) for a bounded number of attempts (`PAYMENT_RECONCILIATION_ATTEMPTS`). Payment status, verification attempts/time, gateway reference, sanitized errors, renewal events, and audit entries remain in Azure SQL. Query a payment with `GET /api/v1/payments/{payment_id}`.

The mock's in-memory ledger is for local demonstration only. Production gateway/webhook reconciliation must rely on the processor's durable transaction ledger. Activity retries reuse the same idempotency key; a provider timeout after a possible charge triggers verification before another payment attempt. Verified charge outcomes and policy updates are separate transactional steps, making replay safe.
