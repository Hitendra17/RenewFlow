# Phase 9: advanced insurance analytics

RenewFlow's analytics are decision-support tools for administrators and agents. They do not decide policy eligibility, renewal acceptance, underwriting, customer pricing, or task ownership. Recommendations remain pending until an authorized human reviews them.

## Explainable churn-risk triage

`rules-v1` is a deterministic, additive heuristic, not a model trained on customer history. The API returns a 0–100 score, a low/medium/high band, the observed feature snapshot, and each factor's contribution. `churn_likelihood` is the score divided by 100 for display; it is explicitly **not a calibrated probability** and should not be used as one.

The heuristic uses only renewal operations data:

| Signal | Added points |
| --- | ---: |
| Baseline | 10 |
| Proposed premium increase above 0%, 5%, 10%, or 20% | 7, 14, 22, or 30 |
| Failed notices | 10 each, capped at 20 |
| Prior declined, expired, or cancelled renewal | 15 each, capped at 25 |
| Declined, failed, or uncertain payment | 7 each, capped at 15 |
| Open renewal inside or past its response deadline | 18 or 25 |
| Open agent task | 5 each, capped at 10 |

The final score is capped at 100. Names, email, phone, age, gender, race, diagnosis, and address are not features. These signals may still reflect service and economic factors that need context; reviewers should inspect the explanation and customer history before acting.

When the score is at least 65 and premium is above the current amount, the engine suggests a retention adjustment capped at 3% and no greater than the observed increase. This is only a suggestion. It does not modify the renewal or send a customer notification.

## Human review and records

Every generated snapshot is stored in `renewal_recommendations` with model version, source fingerprint, source feature values, explanation, suggested amount, and review state. Repeating the same score request against unchanged data on the same date returns the same recommendation. A changed source snapshot produces a new record.

An administrator or agent may approve, modify, or reject a pending recommendation. Approval or modification updates the renewal premium, creates a versioned `RenewalOffer`, and records the reviewer, timestamp, note, resulting amount, a `RenewalEvent`, and an `AuditLog` entry in one database transaction. Rejection leaves the renewal premium unchanged and is also audited. The API prevents a recommendation from being reviewed twice and does not change a renewal after a customer decision has already been recorded.

The system records the approved offer; the existing renewal workflow remains responsible for notification and customer response. Reviewers should use the established workflow to communicate the offer to the customer.

## Portfolio and workflow analytics

The portfolio endpoint reports renewal status counts, closed-renewal conversion, average premium change for policies with a stored recommendation, latest risk-band counts per policy, open agent work by task type, and median days from renewal creation to its current terminal status. Conversion uses only closed outcomes. Premium-change averages include only policies with scored renewals.

Agent priorities rank open tasks using due date, escalation state, and customer follow-up/payment task type. The score adds 40 for an overdue task (20 when due within two days), 20 for escalation, 20 for payment reconciliation/decline, or 15 for callback/modification follow-up, capped at 100. The endpoint returns the score and reasons. It never assigns, reassigns, closes, or escalates a task.

## API

All endpoints require the `ADMIN` or `AGENT` role when `AUTH_REQUIRED=true`:

- `GET /api/v1/admin/analytics/portfolio`
- `GET /api/v1/admin/analytics/agent-priorities?limit=100`
- `GET /api/v1/admin/analytics/recommendations?review_status=PENDING_REVIEW`
- `POST /api/v1/admin/analytics/recommendations/score` with `policy_id` and optional `renewal_id`
- `POST /api/v1/admin/analytics/recommendations/{recommendation_id}/review` with `decision` (`APPROVE`, `MODIFY`, or `REJECT`), optional note, and a positive `modified_premium` for `MODIFY`

Apply migration `0008_analytics_recommendations` with the standard `alembic upgrade head` deployment step before calling these endpoints.

## Validation and limitations

Tests cover feature explanations, duplicate score requests, review idempotency, offer persistence, reviewer audit/event history, input validation, portfolio summaries, and task priority reasons. The synthetic local data supports code-path validation; it is not evidence that the heuristic predicts churn. Do not use the indicator for underwriting or adverse action. Before considering statistical prediction, collect appropriate historical outcome data, validate calibration and fairness with qualified reviewers, document governance, and retain human decision authority.
