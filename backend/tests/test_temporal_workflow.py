import asyncio
from collections import Counter
from uuid import uuid4

import pytest
from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from app.workflows.renewal import PolicyRenewalWorkflow, RenewalWorkflowInput


async def time_skipping_env_or_skip():
    try:
        return await WorkflowEnvironment.start_time_skipping()
    except (RuntimeError, OSError) as exc:
        pytest.skip(
            f"Temporal time-skipping test server could not start in this environment: {exc}"
        )


@pytest.mark.asyncio
async def test_customer_accept_and_duplicate_signal():
    calls = Counter()

    @activity.defn(name="record_renewal_event")
    async def record_event(renewal_id, event_type, payload, event_key):
        calls[event_type] += 1
        if event_type == "WORKFLOW_STARTED" and calls[event_type] == 1:
            raise RuntimeError("transient database outage")

    @activity.defn(name="prepare_renewal")
    async def prepare(renewal_id):
        return {"eligible": True, "days_until_expiry": 30, "days_until_deadline": 20}

    @activity.defn(name="send_renewal_notice")
    async def notice(renewal_id, notice_type):
        calls[notice_type] += 1

    @activity.defn(name="record_customer_decision")
    async def decision(renewal_id, payload):
        calls["decision"] += 1
        return {"days_until_expiry": 30, "days_until_deadline": 20}

    @activity.defn(name="create_agent_task")
    async def task(renewal_id, task_type):
        calls[task_type] += 1

    @activity.defn(name="resolve_agent_task")
    async def resolve(renewal_id, payload):
        calls["resolve"] += 1

    @activity.defn(name="initiate_payment")
    async def initiate_payment(renewal_id, idempotency_key):
        calls["payment_initiated"] += 1
        return {"payment_id": "payment-1", "status": "SUCCEEDED"}

    @activity.defn(name="reconcile_payment")
    async def reconcile_payment(payment_id):
        calls["payment_verified"] += 1
        return {"payment_id": payment_id, "status": "SUCCEEDED"}

    @activity.defn(name="confirm_renewal_after_payment")
    async def confirm_payment(payment_id):
        calls["renewed"] += 1
        return {"status": "RENEWED", "new_expiry_date": "2030-01-01"}

    async with (
        await time_skipping_env_or_skip() as env,
        Worker(
            env.client,
            task_queue="accept-test",
            workflows=[PolicyRenewalWorkflow],
            activities=[
                record_event,
                prepare,
                notice,
                decision,
                task,
                resolve,
                initiate_payment,
                reconcile_payment,
                confirm_payment,
            ],
        ),
    ):
        handle = await env.client.start_workflow(
            PolicyRenewalWorkflow.run,
            RenewalWorkflowInput("renewal-accept", [21, 14, 7]),
            id=f"renewal-accept-{uuid4()}",
            task_queue="accept-test",
        )
        state = await handle.query(PolicyRenewalWorkflow.current_state)
        for _ in range(100):
            if state["status"] == "AWAITING_CUSTOMER":
                break
            await asyncio.sleep(0.05)
            state = await handle.query(PolicyRenewalWorkflow.current_state)
        assert state["status"] == "AWAITING_CUSTOMER"
        await handle.signal(
            PolicyRenewalWorkflow.customer_decision, {"type": "ACCEPT", "signal_id": "decision-1"}
        )
        await handle.signal(
            PolicyRenewalWorkflow.customer_decision,
            {"type": "DECLINE", "signal_id": "decision-duplicate"},
        )
        await handle.signal(
            PolicyRenewalWorkflow.payment_requested, {"idempotency_key": "renewal:test:premium:v1"}
        )
        result = await handle.result()
    assert result["outcome"] == "RENEWED"
    assert calls["decision"] == 1
    assert calls["WORKFLOW_STARTED"] == 2
    assert calls["payment_initiated"] == calls["payment_verified"] == calls["renewed"] == 1


@pytest.mark.asyncio
async def test_no_response_escalates_after_durable_deadline():
    calls = Counter()

    @activity.defn(name="record_renewal_event")
    async def record_event(*args):
        calls[args[1]] += 1

    @activity.defn(name="prepare_renewal")
    async def prepare(renewal_id):
        return {"eligible": True, "days_until_expiry": 1, "days_until_deadline": 1}

    @activity.defn(name="send_renewal_notice")
    async def notice(renewal_id, notice_type):
        calls[notice_type] += 1

    @activity.defn(name="record_customer_decision")
    async def decision(renewal_id, payload):
        return {"days_until_expiry": 1, "days_until_deadline": 1}

    @activity.defn(name="create_agent_task")
    async def task(renewal_id, task_type):
        calls[task_type] += 1

    @activity.defn(name="resolve_agent_task")
    async def resolve(renewal_id, payload):
        pass

    async with (
        await time_skipping_env_or_skip() as env,
        Worker(
            env.client,
            task_queue="escalate-test",
            workflows=[PolicyRenewalWorkflow],
            activities=[record_event, prepare, notice, decision, task, resolve],
        ),
    ):
        handle = await env.client.start_workflow(
            PolicyRenewalWorkflow.run,
            RenewalWorkflowInput("renewal-no-response", [], 2),
            id=f"renewal-no-response-{uuid4()}",
            task_queue="escalate-test",
        )
        result = await handle.result()
    assert result["outcome"] == "ESCALATED"
    assert calls["NO_RESPONSE"] == 1
    assert calls["ESCALATION_WINDOW_EXPIRED"] == 1
