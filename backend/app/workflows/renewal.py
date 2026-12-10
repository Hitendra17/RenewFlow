from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy


@dataclass
class RenewalWorkflowInput:
    renewal_id: str
    reminder_days_before_expiry: list[int] = field(default_factory=lambda: [21, 14, 7])
    escalation_days: int = 7
    payment_reconciliation_attempts: int = 5
    payment_reconciliation_interval_seconds: int = 30


@workflow.defn
class PolicyRenewalWorkflow:
    """Durably coordinate one policy renewal cycle; all I/O runs in Activities."""

    def __init__(self) -> None:
        self._customer_decision: dict[str, Any] | None = None
        self._agent_outcome: dict[str, Any] | None = None
        self._payment_request: dict[str, Any] | None = None
        self._status = "STARTING"
        self._progress: list[str] = []
        self._decision_count = 0

    @workflow.signal
    async def customer_decision(self, decision: dict[str, Any]) -> None:
        if self._customer_decision is None:
            self._customer_decision = decision
            self._decision_count += 1

    @workflow.signal
    async def agent_outcome(self, outcome: dict[str, Any]) -> None:
        if self._agent_outcome is None:
            self._agent_outcome = outcome

    @workflow.signal
    async def payment_requested(self, request: dict[str, Any]) -> None:
        if self._payment_request is None:
            self._payment_request = request

    @workflow.query
    def current_state(self) -> dict[str, Any]:
        return {
            "status": self._status,
            "progress": list(self._progress),
            "customer_decision": self._customer_decision,
            "agent_outcome": self._agent_outcome,
            "payment_status": self._status
            if self._status.startswith("PAYMENT") or self._status == "ACCEPTED_AWAITING_PAYMENT"
            else None,
            "accepted_customer_signals": self._decision_count,
        }

    async def _activity(self, name: str, *args: Any, timeout: int = 30) -> Any:
        return await workflow.execute_activity(
            name,
            args=list(args),
            start_to_close_timeout=timedelta(seconds=timeout),
            retry_policy=RetryPolicy(
                maximum_attempts=5,
                initial_interval=timedelta(seconds=1),
                maximum_interval=timedelta(seconds=30),
                backoff_coefficient=2,
            ),
        )

    async def _wait_for_customer(
        self, renewal_id: str, expiry_days: int, deadline_days: int, reminder_days: list[int]
    ) -> bool:
        self._status = "AWAITING_CUSTOMER"
        scheduled = sorted(
            {d for d in reminder_days if deadline_days <= d < expiry_days}, reverse=True
        )
        remaining = expiry_days

        async def wait_for_customer(days: int) -> bool:
            try:
                await workflow.wait_condition(
                    lambda: self._customer_decision is not None,
                    timeout=timedelta(days=days),
                )
                return True
            except TimeoutError:
                return self._customer_decision is not None

        for day_before in scheduled:
            wait_days = max(0, remaining - day_before)
            if wait_days and await wait_for_customer(wait_days):
                return True
            if self._customer_decision is not None:
                return True
            await self._activity("send_renewal_notice", renewal_id, f"REMINDER_{day_before}_DAYS")
            self._progress.append(f"REMINDER_{day_before}_DAYS_SENT")
            remaining = day_before
        final_wait = max(0, remaining - deadline_days)
        if final_wait and await wait_for_customer(final_wait):
            return True
        return self._customer_decision is not None

    @workflow.run
    async def run(self, params: RenewalWorkflowInput) -> dict[str, Any]:
        renewal_id = params.renewal_id
        self._status = "VALIDATING_ELIGIBILITY"
        await self._activity(
            "record_renewal_event",
            renewal_id,
            "WORKFLOW_STARTED",
            {"workflow_id": workflow.info().workflow_id},
            f"{renewal_id}:workflow-started",
        )
        details = await self._activity("prepare_renewal", renewal_id)
        if not details["eligible"]:
            self._status = "INELIGIBLE"
            self._progress.append("ELIGIBILITY_REJECTED")
            return {"renewal_id": renewal_id, "outcome": "INELIGIBLE", "reason": details["reason"]}
        self._progress.append("ELIGIBILITY_VERIFIED")
        self._status = "OFFER_GENERATED"
        await self._activity("send_renewal_notice", renewal_id, "INITIAL")
        self._progress.append("INITIAL_NOTICE_QUEUED")

        if not await self._wait_for_customer(
            renewal_id,
            details["days_until_expiry"],
            details["days_until_deadline"],
            params.reminder_days_before_expiry,
        ):
            self._status = "ESCALATING_NO_RESPONSE"
            await self._activity("create_agent_task", renewal_id, "NO_RESPONSE")
            self._progress.append("NO_RESPONSE_ESCALATED")
            try:
                await workflow.wait_condition(
                    lambda: self._agent_outcome is not None,
                    timeout=timedelta(days=params.escalation_days),
                )
            except TimeoutError:
                pass
            if self._agent_outcome is None:
                self._status = "ESCALATED"
                await self._activity(
                    "record_renewal_event",
                    renewal_id,
                    "ESCALATION_WINDOW_EXPIRED",
                    {"reason": "NO_RESPONSE"},
                    f"{renewal_id}:escalation-window-expired",
                )
                return {"renewal_id": renewal_id, "outcome": "ESCALATED"}
            await self._activity("resolve_agent_task", renewal_id, self._agent_outcome)
            self._status = "MANUAL_REVIEW"
            return {"renewal_id": renewal_id, "outcome": "MANUAL_REVIEW"}

        return await self._process_decision(renewal_id, params)

    async def _process_decision(
        self, renewal_id: str, params: RenewalWorkflowInput
    ) -> dict[str, Any]:
        while self._customer_decision is not None:
            decision = self._customer_decision
            self._customer_decision = None
            decision_type = str(decision.get("type", "")).upper()
            self._status = f"PROCESSING_{decision_type}"
            result = await self._activity("record_customer_decision", renewal_id, decision)
            self._progress.append(f"CUSTOMER_{decision_type}")
            if decision_type == "ACCEPT":
                self._status = "ACCEPTED_AWAITING_PAYMENT"
                await workflow.wait_condition(lambda: self._payment_request is not None)
                request = self._payment_request
                self._payment_request = None
                key = str(request["idempotency_key"])
                self._status = "PAYMENT_PROCESSING"
                payment = await self._activity("initiate_payment", renewal_id, key)
                self._progress.append("PAYMENT_INITIATED")
                if payment["status"] == "DECLINED":
                    self._status = "PAYMENT_DECLINED"
                    await self._activity(
                        "escalate_payment", renewal_id, payment["payment_id"], "DECLINED"
                    )
                    return {
                        "renewal_id": renewal_id,
                        "payment_id": payment["payment_id"],
                        "outcome": "PAYMENT_DECLINED",
                    }
                for attempt in range(params.payment_reconciliation_attempts):
                    reconciled = await self._activity("reconcile_payment", payment["payment_id"])
                    self._progress.append(
                        f"PAYMENT_VERIFICATION_{attempt + 1}_{reconciled['status']}"
                    )
                    if reconciled["status"] == "SUCCEEDED":
                        renewed = await self._activity(
                            "confirm_renewal_after_payment", payment["payment_id"]
                        )
                        self._status = "RENEWED"
                        self._progress.append("PAYMENT_VERIFIED_POLICY_RENEWED")
                        return {
                            "renewal_id": renewal_id,
                            "payment_id": payment["payment_id"],
                            "outcome": "RENEWED",
                            "new_expiry_date": renewed.get("new_expiry_date"),
                        }
                    if reconciled["status"] == "DECLINED":
                        self._status = "PAYMENT_DECLINED"
                        await self._activity(
                            "escalate_payment", renewal_id, payment["payment_id"], "DECLINED"
                        )
                        return {
                            "renewal_id": renewal_id,
                            "payment_id": payment["payment_id"],
                            "outcome": "PAYMENT_DECLINED",
                        }
                    if attempt + 1 < params.payment_reconciliation_attempts:
                        await workflow.sleep(
                            timedelta(seconds=params.payment_reconciliation_interval_seconds)
                        )
                self._status = "PAYMENT_RECONCILIATION_REQUIRED"
                await self._activity(
                    "escalate_payment", renewal_id, payment["payment_id"], "UNKNOWN"
                )
                await self._activity(
                    "record_renewal_event",
                    renewal_id,
                    "PAYMENT_OUTCOME_UNCERTAIN",
                    {"payment_id": payment["payment_id"]},
                    f"{renewal_id}:payment-outcome-uncertain",
                )
                return {
                    "renewal_id": renewal_id,
                    "payment_id": payment["payment_id"],
                    "outcome": "PAYMENT_RECONCILIATION_REQUIRED",
                }
            if decision_type == "DECLINE":
                self._status = "DECLINED"
                return {"renewal_id": renewal_id, "outcome": "DECLINED"}
            if decision_type == "REQUEST_MODIFICATION":
                self._status = "UNDERWRITING_REVIEW"
                await self._activity("create_agent_task", renewal_id, "MODIFICATION_REQUEST")
                try:
                    await workflow.wait_condition(
                        lambda: self._agent_outcome is not None,
                        timeout=timedelta(days=params.escalation_days),
                    )
                except TimeoutError:
                    pass
                if self._agent_outcome is None:
                    self._status = "ESCALATED"
                    return {"renewal_id": renewal_id, "outcome": "ESCALATED"}
                outcome = self._agent_outcome
                self._agent_outcome = None
                await self._activity("resolve_agent_task", renewal_id, outcome)
                if str(outcome.get("type", "")).upper() == "REVISED_OFFER":
                    self._progress.append("REVISED_OFFER_ISSUED")
                    await self._activity("send_renewal_notice", renewal_id, "REVISED_OFFER")
                    if not await self._wait_for_customer(
                        renewal_id,
                        result["days_until_expiry"],
                        result["days_until_deadline"],
                        params.reminder_days_before_expiry,
                    ):
                        self._status = "ESCALATED"
                        await self._activity("create_agent_task", renewal_id, "NO_RESPONSE")
                        return {"renewal_id": renewal_id, "outcome": "ESCALATED"}
                    continue
                self._status = "MANUAL_REVIEW"
                return {"renewal_id": renewal_id, "outcome": "MANUAL_REVIEW"}
            if decision_type == "REQUEST_AGENT_CALLBACK":
                self._status = "AGENT_CALLBACK_PENDING"
                await self._activity("create_agent_task", renewal_id, "CALLBACK")
                try:
                    await workflow.wait_condition(
                        lambda: self._agent_outcome is not None,
                        timeout=timedelta(days=params.escalation_days),
                    )
                except TimeoutError:
                    pass
                if self._agent_outcome is None:
                    self._status = "ESCALATED"
                    return {"renewal_id": renewal_id, "outcome": "ESCALATED"}
                outcome = self._agent_outcome
                self._agent_outcome = None
                await self._activity("resolve_agent_task", renewal_id, outcome)
                if str(outcome.get("type", "")).upper() == "CUSTOMER_ACCEPTED":
                    self._status = "ACCEPTED_AWAITING_PAYMENT"
                    return {"renewal_id": renewal_id, "outcome": "ACCEPTED_AWAITING_PAYMENT"}
                if str(outcome.get("type", "")).upper() == "CUSTOMER_DECLINED":
                    self._status = "DECLINED"
                    return {"renewal_id": renewal_id, "outcome": "DECLINED"}
                self._status = "AWAITING_CUSTOMER"
                try:
                    await workflow.wait_condition(
                        lambda: self._customer_decision is not None,
                        timeout=timedelta(days=params.escalation_days),
                    )
                except TimeoutError:
                    self._status = "ESCALATED"
                    return {"renewal_id": renewal_id, "outcome": "ESCALATED"}
                if self._customer_decision is None:
                    self._status = "ESCALATED"
                    return {"renewal_id": renewal_id, "outcome": "ESCALATED"}
                continue
        return {"renewal_id": renewal_id, "outcome": "MANUAL_REVIEW"}
