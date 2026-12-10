"""Insert deterministic, fictional demonstration records into an empty or seeded database."""

import asyncio
from datetime import date, timedelta
from decimal import Decimal

from app.db.session import SessionFactory
from app.models import (
    AgentTask,
    AuditLog,
    Customer,
    Payment,
    Policy,
    Renewal,
    RenewalEvent,
    RenewalNotice,
    RenewalOffer,
)

CUSTOMERS = [
    Customer(
        customer_id="10000000-0000-4000-8000-000000000001",
        first_name="Aarav",
        last_name="Mehta",
        email="aarav.mehta@example.test",
        phone="+91-9000000001",
        communication_preferences="email,sms",
    ),
    Customer(
        customer_id="10000000-0000-4000-8000-000000000002",
        first_name="Mira",
        last_name="Iyer",
        email="mira.iyer@example.test",
        phone="+91-9000000002",
        communication_preferences="email",
    ),
    Customer(
        customer_id="10000000-0000-4000-8000-000000000003",
        first_name="Kabir",
        last_name="Rao",
        email="kabir.rao@example.test",
        phone="+91-9000000003",
        communication_preferences="sms",
    ),
]


async def seed() -> None:
    today = date.today()
    policies = [
        Policy(
            policy_id="20000000-0000-4000-8000-000000000001",
            policy_number="RF-HL-DEMO-001",
            customer_id=CUSTOMERS[0].customer_id,
            policy_type="HEALTH",
            coverage_amount=Decimal(2500000),
            premium_amount=Decimal(28400),
            start_date=today - timedelta(days=345),
            expiry_date=today + timedelta(days=20),
            policy_status="ACTIVE",
            auto_renew_enabled=False,
        ),
        Policy(
            policy_id="20000000-0000-4000-8000-000000000002",
            policy_number="RF-MT-DEMO-002",
            customer_id=CUSTOMERS[1].customer_id,
            policy_type="MOTOR",
            coverage_amount=Decimal(850000),
            premium_amount=Decimal(17600),
            start_date=today - timedelta(days=350),
            expiry_date=today + timedelta(days=15),
            policy_status="ACTIVE",
            auto_renew_enabled=False,
        ),
        Policy(
            policy_id="20000000-0000-4000-8000-000000000003",
            policy_number="RF-HL-DEMO-003",
            customer_id=CUSTOMERS[2].customer_id,
            policy_type="HEALTH",
            coverage_amount=Decimal(1500000),
            premium_amount=Decimal(22100),
            start_date=today - timedelta(days=365),
            expiry_date=today - timedelta(days=1),
            policy_status="EXPIRED",
            auto_renew_enabled=False,
        ),
    ]
    renewals = [
        Renewal(
            renewal_id="30000000-0000-4000-8000-000000000001",
            policy_id=policies[0].policy_id,
            renewal_cycle=2,
            renewal_status="PENDING",
            proposed_premium=Decimal(30100),
            renewal_start_date=policies[0].expiry_date + timedelta(days=1),
            response_deadline=policies[0].expiry_date - timedelta(days=7),
        ),
        Renewal(
            renewal_id="30000000-0000-4000-8000-000000000002",
            policy_id=policies[1].policy_id,
            renewal_cycle=2,
            renewal_status="OFFERED",
            proposed_premium=Decimal(18250),
            renewal_start_date=policies[1].expiry_date + timedelta(days=1),
            response_deadline=policies[1].expiry_date - timedelta(days=7),
        ),
    ]
    entities = [
        *CUSTOMERS,
        *policies,
        *renewals,
        RenewalOffer(
            offer_id="40000000-0000-4000-8000-000000000001",
            renewal_id=renewals[0].renewal_id,
            premium_amount=Decimal(30100),
            coverage_details='{"plan":"Health Plus","coverage_amount":2500000}',
            offer_version=1,
            offer_status="OFFERED",
        ),
        RenewalOffer(
            offer_id="40000000-0000-4000-8000-000000000002",
            renewal_id=renewals[1].renewal_id,
            premium_amount=Decimal(18250),
            coverage_details='{"plan":"Motor Comprehensive","coverage_amount":850000}',
            offer_version=1,
            offer_status="OFFERED",
        ),
        RenewalNotice(
            notice_id="60000000-0000-4000-8000-000000000001",
            renewal_id=renewals[0].renewal_id,
            notification_type="INITIAL_RENEWAL",
            channel="email",
            delivery_status="SENT",
            idempotency_key="demo-notice-001",
        ),
        Payment(
            payment_id="70000000-0000-4000-8000-000000000001",
            renewal_id=renewals[1].renewal_id,
            amount=Decimal(18250),
            payment_status="PENDING",
            idempotency_key="demo-payment-001",
        ),
        AgentTask(
            task_id="80000000-0000-4000-8000-000000000001",
            renewal_id=renewals[0].renewal_id,
            task_type="RETENTION_FOLLOWUP",
            task_status="OPEN",
            due_date=today + timedelta(days=5),
        ),
        RenewalEvent(
            event_id="50000000-0000-4000-8000-000000000001",
            renewal_id=renewals[0].renewal_id,
            event_type="RENEWAL_CREATED",
            event_payload='{"source":"demo_seed"}',
        ),
        AuditLog(
            audit_id="90000000-0000-4000-8000-000000000001",
            action="DEMO_DATA_SEEDED",
            entity_type="Renewal",
            entity_id=renewals[0].renewal_id,
            metadata_json='{"synthetic":true}',
        ),
    ]
    async with SessionFactory() as session:
        for entity in entities:
            model = type(entity)
            pk = getattr(entity, model.__mapper__.primary_key[0].key)
            if await session.get(model, pk) is None:
                session.add(entity)
        await session.commit()


if __name__ == "__main__":
    asyncio.run(seed())
