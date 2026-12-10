from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.activities import renewal as activities
from app.db.base import Base
from app.integrations.payments.gateway import MockPaymentGateway
from app.models import AuditLog, Customer, Payment, Policy, Renewal, RenewalEvent


async def setup_accepted_renewal(tmp_path, monkeypatch, scenario):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / f'payments-{scenario}.db'}", poolclass=NullPool
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    monkeypatch.setattr(activities, "SessionFactory", sessions)
    gateway = MockPaymentGateway(scenario)
    monkeypatch.setattr(activities, "get_payment_gateway", lambda: gateway)
    customer = Customer(
        customer_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        first_name="Pay",
        last_name="Test",
        email="pay@example.test",
    )
    policy = Policy(
        policy_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        policy_number="RF-PAY-1",
        customer_id=customer.customer_id,
        policy_type="HEALTH",
        coverage_amount=Decimal(100000),
        premium_amount=Decimal(1000),
        start_date=date.today() - timedelta(days=365),
        expiry_date=date.today(),
        policy_status="ACTIVE",
    )
    renewal = Renewal(
        renewal_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        policy_id=policy.policy_id,
        renewal_cycle=1,
        renewal_status="ACCEPTED",
        proposed_premium=Decimal(1060),
        renewal_start_date=date.today() + timedelta(days=1),
        response_deadline=date.today(),
    )
    async with sessions() as session:
        session.add_all([customer, policy, renewal])
        await session.commit()
    return engine, sessions, gateway, renewal, policy


@pytest.mark.asyncio
async def test_success_requires_gateway_verification_and_is_idempotent(tmp_path, monkeypatch):
    engine, sessions, _gateway, renewal, policy = await setup_accepted_renewal(
        tmp_path, monkeypatch, "success"
    )
    key = f"renewal:{renewal.renewal_id}:premium:v1"
    initial = await activities.initiate_payment(renewal.renewal_id, key)
    assert initial["status"] == "SUCCEEDED"
    with pytest.raises(ValueError, match="verified payment success"):
        await activities.confirm_renewal_after_payment(initial["payment_id"])
    verified = await activities.reconcile_payment(initial["payment_id"])
    assert verified["status"] == "SUCCEEDED"
    assert verified["verification_attempts"] == 1
    renewed = await activities.confirm_renewal_after_payment(initial["payment_id"])
    assert renewed["status"] == "RENEWED"
    await activities.initiate_payment(renewal.renewal_id, key)
    await activities.confirm_renewal_after_payment(initial["payment_id"])
    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(Payment)) == 1
        assert (
            await session.scalar(
                select(func.count())
                .select_from(RenewalEvent)
                .where(RenewalEvent.event_type == "POLICY_RENEWED")
            )
            == 1
        )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "POLICY_RENEWED_AFTER_PAYMENT")
            )
            == 1
        )
        updated = await session.get(Policy, policy.policy_id)
        assert updated.start_date == renewal.renewal_start_date
        assert updated.premium_amount == Decimal("1060.00")
    await engine.dispose()


@pytest.mark.asyncio
async def test_timeout_after_charge_is_reconciled_without_second_charge(tmp_path, monkeypatch):
    engine, _sessions, gateway, renewal, _ = await setup_accepted_renewal(
        tmp_path, monkeypatch, "timeout_after_success"
    )
    key = f"renewal:{renewal.renewal_id}:premium:v1"
    started = await activities.initiate_payment(renewal.renewal_id, key)
    assert started["status"] == "UNKNOWN"
    verified = await activities.reconcile_payment(started["payment_id"])
    assert verified["status"] == "SUCCEEDED"
    assert len(gateway.transactions) == 1
    await activities.confirm_renewal_after_payment(started["payment_id"])
    await engine.dispose()


@pytest.mark.asyncio
async def test_decline_and_delayed_pending_outcomes(tmp_path, monkeypatch):
    engine, sessions, _, renewal, policy = await setup_accepted_renewal(
        tmp_path, monkeypatch, "decline"
    )
    key = f"renewal:{renewal.renewal_id}:premium:v1"
    declined = await activities.initiate_payment(renewal.renewal_id, key)
    assert (await activities.reconcile_payment(declined["payment_id"]))["status"] == "DECLINED"
    with pytest.raises(ValueError, match="verified payment success"):
        await activities.confirm_renewal_after_payment(declined["payment_id"])
    async with sessions() as session:
        assert (await session.get(Policy, policy.policy_id)).expiry_date == policy.expiry_date
    await engine.dispose()

    engine, _, _, renewal, _ = await setup_accepted_renewal(
        tmp_path, monkeypatch, "pending_then_success"
    )
    key = f"renewal:{renewal.renewal_id}:premium:v1"
    pending = await activities.initiate_payment(renewal.renewal_id, key)
    assert pending["status"] == "PENDING"
    assert (await activities.reconcile_payment(pending["payment_id"]))["status"] == "PENDING"
    assert (await activities.reconcile_payment(pending["payment_id"]))["status"] == "SUCCEEDED"
    await engine.dispose()


@pytest.mark.asyncio
async def test_unknown_outcome_stays_unrenewed_for_reconciliation(tmp_path, monkeypatch):
    engine, sessions, _, renewal, policy = await setup_accepted_renewal(
        tmp_path, monkeypatch, "timeout_unknown"
    )
    key = f"renewal:{renewal.renewal_id}:premium:v1"
    payment = await activities.initiate_payment(renewal.renewal_id, key)
    assert payment["status"] == "UNKNOWN"
    for _ in range(3):
        current = await activities.reconcile_payment(payment["payment_id"])
        assert current["status"] == "UNKNOWN"
    with pytest.raises(ValueError, match="verified payment success"):
        await activities.confirm_renewal_after_payment(payment["payment_id"])
    await activities.escalate_payment(renewal.renewal_id, payment["payment_id"], "UNKNOWN")
    async with sessions() as session:
        assert (await session.get(Policy, policy.policy_id)).expiry_date == policy.expiry_date
        assert (await session.get(Renewal, renewal.renewal_id)).renewal_status == "MANUAL_REVIEW"
    await engine.dispose()
