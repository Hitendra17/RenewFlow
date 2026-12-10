from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from temporalio.exceptions import WorkflowAlreadyStartedError

from app.core.config import settings
from app.db.session import SessionFactory
from app.models import Policy, Renewal, RenewalEvent
from app.temporal.client import temporal_client
from app.workflows.renewal import PolicyRenewalWorkflow, RenewalWorkflowInput


async def ensure_renewal_cycles(window_days: int | None = None) -> int:
    """Materialize a unique renewal row for each active policy entering its renewal window."""
    window = window_days if window_days is not None else settings.renewal_window_days
    today = date.today()
    async with SessionFactory() as session:
        policies = list(
            (
                await session.scalars(
                    select(Policy).where(
                        Policy.policy_status == "ACTIVE",
                        Policy.expiry_date >= today,
                        Policy.expiry_date <= today + timedelta(days=window),
                    )
                )
            ).all()
        )
        created = 0
        for policy in policies:
            current_period = await session.scalar(
                select(Renewal.renewal_id).where(
                    Renewal.policy_id == policy.policy_id,
                    Renewal.renewal_start_date == policy.expiry_date + timedelta(days=1),
                )
            )
            if current_period:
                continue
            current_cycle = await session.scalar(
                select(func.max(Renewal.renewal_cycle)).where(Renewal.policy_id == policy.policy_id)
            )
            cycle = (current_cycle or 0) + 1
            exists = await session.scalar(
                select(Renewal.renewal_id).where(
                    Renewal.policy_id == policy.policy_id, Renewal.renewal_cycle == cycle
                )
            )
            if exists:
                continue
            renewal = Renewal(
                policy_id=policy.policy_id,
                renewal_cycle=cycle,
                renewal_status="PENDING",
                proposed_premium=Decimal(policy.premium_amount),
                renewal_start_date=policy.expiry_date + timedelta(days=1),
                response_deadline=max(today, policy.expiry_date - timedelta(days=7)),
            )
            session.add(renewal)
            await session.flush()
            session.add(
                RenewalEvent(
                    renewal_id=renewal.renewal_id,
                    event_type="RENEWAL_CYCLE_CREATED",
                    event_key=f"{policy.policy_id}:cycle:{cycle}:created",
                    event_payload='{"source":"renewal_scheduler"}',
                )
            )
            created += 1
        await session.commit()
        return created


async def start_renewal_workflow(renewal_id: str) -> dict:
    async with SessionFactory() as session:
        renewal = await session.get(Renewal, renewal_id)
        if renewal is None:
            raise ValueError(f"Renewal {renewal_id} does not exist")
        policy = await session.get(Policy, renewal.policy_id)
        if policy is None:
            raise ValueError(f"Policy for renewal {renewal_id} does not exist")
        workflow_id = f"renewal-{policy.policy_id}-{renewal.renewal_cycle}"
        params = RenewalWorkflowInput(
            renewal_id=renewal_id,
            payment_reconciliation_attempts=settings.payment_reconciliation_attempts,
            payment_reconciliation_interval_seconds=settings.payment_reconciliation_interval_seconds,
        )

    client = await temporal_client()
    try:
        handle = await client.start_workflow(
            PolicyRenewalWorkflow.run,
            params,
            id=workflow_id,
            task_queue=settings.temporal_task_queue,
        )
        started = True
    except WorkflowAlreadyStartedError:
        handle = client.get_workflow_handle(workflow_id)
        started = False

    async with SessionFactory() as session:
        renewal = await session.get(Renewal, renewal_id)
        if renewal:
            renewal.workflow_id = workflow_id
            await session.commit()
    return {
        "renewal_id": renewal_id,
        "workflow_id": workflow_id,
        "started": started,
        "run_id": handle.first_execution_run_id,
    }


async def start_pending_renewals(limit: int = 100) -> list[dict]:
    await ensure_renewal_cycles()
    async with SessionFactory() as session:
        rows = list(
            (
                await session.scalars(
                    select(Renewal.renewal_id)
                    .where(Renewal.renewal_status.in_(["PENDING", "OFFERED"]))
                    .order_by(Renewal.response_deadline)
                    .limit(limit)
                )
            ).all()
        )
    results = []
    for renewal_id in rows:
        results.append(await start_renewal_workflow(renewal_id))
    return results
