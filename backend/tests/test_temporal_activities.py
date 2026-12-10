from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.activities import renewal as activities
from app.db.base import Base
from app.models import (
    AgentTask,
    AuditLog,
    Customer,
    Policy,
    Renewal,
    RenewalEvent,
    RenewalNotice,
    RenewalOffer,
)


@pytest.mark.asyncio
async def test_renewal_activities_are_idempotent(tmp_path, monkeypatch):
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'activities.db'}", poolclass=NullPool
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    monkeypatch.setattr(activities, "SessionFactory", sessions)
    customer = Customer(
        customer_id="11111111-1111-4111-8111-111111111111",
        first_name="Test",
        last_name="Policyholder",
        email="test@example.test",
        phone="+15555550123",
        communication_preferences="email,sms",
    )
    policy = Policy(
        policy_id="22222222-2222-4222-8222-222222222222",
        policy_number="RF-ACTIVITY-1",
        customer_id=customer.customer_id,
        policy_type="HEALTH",
        coverage_amount=Decimal(1000000),
        premium_amount=Decimal(10000),
        start_date=date.today() - timedelta(days=345),
        expiry_date=date.today() + timedelta(days=20),
        policy_status="ACTIVE",
    )
    renewal = Renewal(
        renewal_id="33333333-3333-4333-8333-333333333333",
        policy_id=policy.policy_id,
        renewal_cycle=1,
        renewal_status="PENDING",
        proposed_premium=Decimal(10000),
        renewal_start_date=policy.expiry_date + timedelta(days=1),
        response_deadline=policy.expiry_date - timedelta(days=7),
    )
    async with sessions() as session:
        session.add_all([customer, policy, renewal])
        await session.commit()

    eligible = await activities.prepare_renewal(renewal.renewal_id)
    assert eligible["eligible"] is True
    assert Decimal(eligible["premium"]) == Decimal("10600.00")
    await activities.prepare_renewal(renewal.renewal_id)
    from app.integrations.notifications.providers import MockProvider

    email_provider = MockProvider("email")
    email_provider.failures_remaining = 1
    sms_provider = MockProvider("sms")
    monkeypatch.setattr(
        activities,
        "get_provider",
        lambda channel: email_provider if channel == "email" else sms_provider,
    )
    with pytest.raises(RuntimeError, match="Injected local email provider failure"):
        await activities.send_renewal_notice(renewal.renewal_id, "INITIAL")
    await activities.send_renewal_notice(renewal.renewal_id, "INITIAL")
    await activities.send_renewal_notice(renewal.renewal_id, "INITIAL")
    await activities.record_renewal_event(renewal.renewal_id, "TEST_EVENT", {}, "test-event-key")
    await activities.record_renewal_event(renewal.renewal_id, "TEST_EVENT", {}, "test-event-key")
    decision = {"type": "REQUEST_AGENT_CALLBACK", "signal_id": "callback-1"}
    await activities.record_customer_decision(renewal.renewal_id, decision)
    await activities.record_customer_decision(renewal.renewal_id, decision)
    await activities.create_agent_task(renewal.renewal_id, "CALLBACK")
    await activities.create_agent_task(renewal.renewal_id, "CALLBACK")

    async with sessions() as session:
        assert await session.scalar(select(func.count()).select_from(RenewalOffer)) == 1
        assert await session.scalar(select(func.count()).select_from(RenewalNotice)) == 2
        email_notice = await session.scalar(
            select(RenewalNotice).where(RenewalNotice.channel == "email")
        )
        sms_notice = await session.scalar(
            select(RenewalNotice).where(RenewalNotice.channel == "sms")
        )
        assert (email_notice.delivery_status, email_notice.attempt_count) == ("SENT", 2)
        assert (sms_notice.delivery_status, sms_notice.attempt_count) == ("SENT", 1)
        assert await session.scalar(select(func.count()).select_from(AuditLog)) == 3
        assert await session.scalar(select(func.count()).select_from(AgentTask)) == 1
        assert (
            await session.scalar(
                select(func.count())
                .select_from(RenewalEvent)
                .where(RenewalEvent.event_key == "test-event-key")
            )
            == 1
        )
        stored = await session.get(Renewal, renewal.renewal_id)
        assert stored.renewal_status == "MANUAL_REVIEW"
    await engine.dispose()
