import asyncio
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db.base import Base
from app.db.session import get_session
from app.main import app
from app.models import AuditLog


@pytest.fixture
def client(tmp_path) -> Iterator[TestClient]:
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'domain-test.db'}", poolclass=NullPool
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def prepare():
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)

    asyncio.run(prepare())

    async def override_session():
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    app.state.test_session_factory = sessions
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    del app.state.test_session_factory

    async def cleanup():
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
        await engine.dispose()

    asyncio.run(cleanup())


def create_customer(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/customers",
        json={
            "first_name": "Anika",
            "last_name": "Shah",
            "email": "anika@example.test",
            "phone": "+91-9000000099",
            "communication_preferences": ["email", "sms"],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_customer_policy_crud_and_audit(client: TestClient):
    customer = create_customer(client)
    assert customer["communication_preferences"] == ["email", "sms"]
    assert client.get("/api/v1/customers").json()[0]["customer_id"] == customer["customer_id"]
    assert client.get(f"/api/v1/customers/{customer['customer_id']}").status_code == 200
    policy_response = client.post(
        "/api/v1/policies",
        json={
            "policy_number": "RF-HEALTH-1234",
            "customer_id": customer["customer_id"],
            "policy_type": "HEALTH",
            "coverage_amount": "1000000.00",
            "premium_amount": "12000.00",
            "start_date": "2026-01-01",
            "expiry_date": "2027-01-01",
        },
    )
    assert policy_response.status_code == 201, policy_response.text
    policy = policy_response.json()
    assert policy["policy_status"] == "ACTIVE"
    assert client.get(f"/api/v1/policies/{policy['policy_id']}").status_code == 200
    assert len(client.get(f"/api/v1/policies?customer_id={customer['customer_id']}").json()) == 1
    duplicate_policy = client.post(
        "/api/v1/policies", json={**policy_response.json(), "policy_id": None}
    )
    assert duplicate_policy.status_code == 409
    updated = client.patch(
        f"/api/v1/policies/{policy['policy_id']}", json={"premium_amount": "12500"}
    )
    assert updated.status_code == 200
    assert updated.json()["premium_amount"] == "12500.00"
    assert (
        client.patch(
            f"/api/v1/customers/{customer['customer_id']}", json={"first_name": "Anika S"}
        ).json()["first_name"]
        == "Anika S"
    )

    async def audit_count():
        async with app.state.test_session_factory() as session:
            return len((await session.scalars(select(AuditLog))).all())

    assert asyncio.run(audit_count()) == 4
    assert client.delete(f"/api/v1/policies/{policy['policy_id']}").status_code == 204
    assert client.delete(f"/api/v1/customers/{customer['customer_id']}").status_code == 204


def test_validation_conflicts_and_referential_delete_protection(client: TestClient):
    invalid = client.post(
        "/api/v1/customers",
        json={
            "first_name": "",
            "last_name": "Test",
            "email": "bad",
            "communication_preferences": ["fax"],
        },
    )
    assert invalid.status_code == 422
    customer = create_customer(client)
    duplicate = client.post(
        "/api/v1/customers",
        json={"first_name": "Anika", "last_name": "Other", "email": "anika@example.test"},
    )
    assert duplicate.status_code == 409
    policy = client.post(
        "/api/v1/policies",
        json={
            "policy_number": "RF-HEALTH-1234",
            "customer_id": customer["customer_id"],
            "policy_type": "HEALTH",
            "coverage_amount": "1000",
            "premium_amount": "100",
            "start_date": "2026-01-01",
            "expiry_date": "2027-01-01",
        },
    ).json()
    assert client.delete(f"/api/v1/customers/{customer['customer_id']}").status_code == 409
    assert client.delete(f"/api/v1/policies/{policy['policy_id']}").status_code == 204
    assert client.delete(f"/api/v1/customers/{customer['customer_id']}").status_code == 204
    invalid_policy = client.post(
        "/api/v1/policies",
        json={
            "policy_number": "RF-BAD-1",
            "customer_id": customer["customer_id"],
            "policy_type": "HEALTH",
            "coverage_amount": "0",
            "premium_amount": "100",
            "start_date": "2027-01-01",
            "expiry_date": "2026-01-01",
        },
    )
    assert invalid_policy.status_code == 422
    missing_customer = client.post(
        "/api/v1/policies",
        json={
            "policy_number": "RF-HEALTH-1234",
            "customer_id": "00000000-0000-0000-0000-000000000001",
            "policy_type": "HEALTH",
            "coverage_amount": "1000",
            "premium_amount": "100",
            "start_date": "2026-01-01",
            "expiry_date": "2027-01-01",
        },
    )
    assert missing_customer.status_code == 404


def test_phase_six_operations_lists_and_metrics(client: TestClient, monkeypatch):
    from datetime import date, timedelta
    from decimal import Decimal

    from app.models import AgentTask, Payment, Renewal

    customer = create_customer(client)
    policy_response = client.post(
        "/api/v1/policies",
        json={
            "policy_number": "RF-OPS-1234",
            "customer_id": customer["customer_id"],
            "policy_type": "HEALTH",
            "coverage_amount": "100000.00",
            "premium_amount": "1000.00",
            "start_date": str(date.today() - timedelta(days=100)),
            "expiry_date": str(date.today() + timedelta(days=30)),
        },
    )
    assert policy_response.status_code == 201
    policy = policy_response.json()
    renewal = Renewal(
        renewal_id="66666666-6666-4666-8666-666666666666",
        policy_id=policy["policy_id"],
        renewal_cycle=1,
        renewal_status="OFFERED",
        proposed_premium=Decimal("1050.00"),
        renewal_start_date=date.today() + timedelta(days=31),
        response_deadline=date.today() + timedelta(days=21),
        workflow_id="renewal-test-ops-1",
    )

    async def insert_records():
        async with client.app.state.test_session_factory() as session:
            session.add(renewal)
            session.add(
                AgentTask(
                    task_id="77777777-7777-4777-8777-777777777777",
                    renewal_id=renewal.renewal_id,
                    task_type="CALLBACK",
                    task_status="OPEN",
                    due_date=date.today() + timedelta(days=1),
                )
            )
            session.add(
                Payment(
                    payment_id="88888888-8888-4888-8888-888888888888",
                    renewal_id=renewal.renewal_id,
                    amount=Decimal("1050.00"),
                    payment_status="UNKNOWN",
                    idempotency_key="renewal:ops-test:premium:v1",
                )
            )
            await session.commit()

    asyncio.run(insert_records())

    tasks = client.get("/api/v1/agents/tasks?status=open")
    assert tasks.status_code == 200
    assert tasks.json()[0]["policy_number"] == "RF-OPS-1234"
    assert tasks.json()[0]["task_status"] == "OPEN"
    workflows = client.get("/api/v1/admin/workflows")
    assert workflows.status_code == 200
    assert workflows.json()[0]["workflow_id"] == "renewal-test-ops-1"
    payments = client.get("/api/v1/payments?status=unknown")
    assert payments.status_code == 200
    assert payments.json()[0]["payment_status"] == "UNKNOWN"
    metrics = client.get("/api/v1/admin/renewal-metrics")
    assert metrics.status_code == 200
    assert metrics.json()["open_agent_tasks"] == 1
    assert metrics.json()["payment_issues"] == 1

    from app.api import operations_routes

    class FakeHandle:
        signal_name = None
        payload = None

        async def signal(self, signal, payload):
            self.signal_name = signal.__name__
            self.payload = payload

    handle = FakeHandle()

    class FakeClient:
        def get_workflow_handle(self, workflow_id):
            assert workflow_id == "renewal-test-ops-1"
            return handle

    async def fake_temporal_client():
        return FakeClient()

    monkeypatch.setattr(operations_routes, "temporal_client", fake_temporal_client)
    resolved = client.post(
        "/api/v1/agents/tasks/77777777-7777-4777-8777-777777777777/resolve",
        json={"type": "REVISED_OFFER", "details": "Adjusted premium and coverage."},
    )
    assert resolved.status_code == 200
    assert resolved.json()["task_status"] == "RESOLVED"
    assert resolved.json()["signal_sent"] is True
    assert handle.signal_name == "agent_outcome"
    assert handle.payload["type"] == "REVISED_OFFER"


def test_authentication_and_role_boundaries(client: TestClient, monkeypatch):
    from datetime import date, timedelta
    from decimal import Decimal

    from app.core.config import settings
    from app.core.security import hash_password
    from app.models import AgentTask, Customer, Policy, Renewal, User

    monkeypatch.setattr(settings, "auth_required", True)

    async def insert_users():
        async with client.app.state.test_session_factory() as session:
            session.add_all(
                [
                    User(
                        user_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                        email="admin@example.test",
                        password_hash=hash_password("correct horse battery staple"),
                        role="ADMIN",
                    ),
                    User(
                        user_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
                        email="agent@example.test",
                        password_hash=hash_password("another strong passphrase"),
                        role="AGENT",
                    ),
                ]
            )
            await session.commit()

    asyncio.run(insert_users())

    assert client.get("/api/v1/customers").status_code == 401
    bad_password = client.post(
        "/api/v1/auth/login", json={"email": "admin@example.test", "password": "wrong"}
    )
    assert bad_password.status_code == 401
    admin_login = client.post(
        "/api/v1/auth/login",
        json={"email": "ADMIN@example.test", "password": "correct horse battery staple"},
    )
    assert admin_login.status_code == 200
    admin_token = admin_login.json()["access_token"]
    assert (
        client.get(
            "/api/v1/customers", headers={"Authorization": f"Bearer {admin_token}"}
        ).status_code
        == 200
    )

    agent_login = client.post(
        "/api/v1/auth/login",
        json={"email": "agent@example.test", "password": "another strong passphrase"},
    )
    assert agent_login.status_code == 200
    agent_headers = {"Authorization": f"Bearer {agent_login.json()['access_token']}"}
    assert client.get("/api/v1/admin/dashboard", headers=agent_headers).status_code == 403
    assert client.get("/api/v1/agents/tasks", headers=agent_headers).status_code == 200
    assert client.get("/metrics", headers=agent_headers).status_code == 403

    async def insert_unassigned_task():
        async with client.app.state.test_session_factory() as session:
            customer = Customer(
                customer_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc",
                first_name="Asha",
                last_name="Test",
                email="asha@example.test",
            )
            policy = Policy(
                policy_id="dddddddd-dddd-4ddd-8ddd-dddddddddddd",
                policy_number="RF-AUTH-123",
                customer_id=customer.customer_id,
                policy_type="HEALTH",
                coverage_amount=Decimal(100000),
                premium_amount=Decimal(1000),
                start_date=date.today() - timedelta(days=100),
                expiry_date=date.today() + timedelta(days=20),
            )
            renewal = Renewal(
                renewal_id="eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
                policy_id=policy.policy_id,
                renewal_cycle=1,
                renewal_status="OFFERED",
                proposed_premium=Decimal(1050),
                renewal_start_date=date.today() + timedelta(days=21),
                response_deadline=date.today() + timedelta(days=13),
                workflow_id="renewal-auth-test",
            )
            session.add_all(
                [
                    customer,
                    policy,
                    renewal,
                    AgentTask(
                        task_id="ffffffff-ffff-4fff-8fff-ffffffffffff",
                        renewal_id=renewal.renewal_id,
                        assigned_agent_id="00000000-0000-4000-8000-000000000000",
                        task_type="CALLBACK",
                        task_status="OPEN",
                        due_date=date.today() + timedelta(days=1),
                    ),
                ]
            )
            await session.commit()

    asyncio.run(insert_unassigned_task())
    assert (
        client.post(
            "/api/v1/renewals/eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee/agent-outcome",
            headers=agent_headers,
            json={"type": "CUSTOMER_ACCEPTED"},
        ).status_code
        == 403
    )

    inactive = client.post(
        "/api/v1/auth/users",
        headers=agent_headers,
        json={
            "email": "unauthorized@example.test",
            "password": "another very strong passphrase",
            "role": "ADMIN",
        },
    )
    assert inactive.status_code == 403


def test_customer_response_api_signals_existing_workflow(client: TestClient, monkeypatch):
    from datetime import date, timedelta
    from decimal import Decimal

    from app.api import workflow_routes
    from app.models import Renewal

    customer = create_customer(client)
    policy = client.post(
        "/api/v1/policies",
        json={
            "policy_number": "RF-SIGNAL-1",
            "customer_id": customer["customer_id"],
            "policy_type": "HEALTH",
            "coverage_amount": "100000",
            "premium_amount": "1000",
            "start_date": str(date.today() - timedelta(days=100)),
            "expiry_date": str(date.today() + timedelta(days=20)),
        },
    ).json()
    renewal = Renewal(
        renewal_id="44444444-4444-4444-8444-444444444444",
        policy_id=policy["policy_id"],
        renewal_cycle=1,
        renewal_status="OFFERED",
        proposed_premium=Decimal(1060),
        renewal_start_date=date.today() + timedelta(days=21),
        response_deadline=date.today() + timedelta(days=13),
        workflow_id="renewal-demo-1",
    )

    async def insert_renewal():
        async with client.app.state.test_session_factory() as session:
            session.add(renewal)
            await session.commit()

    asyncio.run(insert_renewal())

    class FakeHandle:
        signal_name = None
        payload = None

        async def signal(self, signal, payload):
            self.signal_name = signal.__name__
            self.payload = payload

    handle = FakeHandle()

    class FakeClient:
        def get_workflow_handle(self, workflow_id):
            assert workflow_id == "renewal-demo-1"
            return handle

    async def fake_temporal_client():
        return FakeClient()

    monkeypatch.setattr(workflow_routes, "temporal_client", fake_temporal_client)

    response = client.post(
        f"/api/v1/renewals/{renewal.renewal_id}/decision", json={"type": "ACCEPT"}
    )
    assert response.status_code == 202
    assert handle.signal_name == "customer_decision"
    assert handle.payload["type"] == "ACCEPT"


def test_payment_request_is_forwarded_as_idempotent_workflow_signal(
    client: TestClient, monkeypatch
):
    from datetime import date, timedelta
    from decimal import Decimal

    from app.api import payment_routes
    from app.models import Renewal

    customer = create_customer(client)
    policy = client.post(
        "/api/v1/policies",
        json={
            "policy_number": "RF-PAY-API-1",
            "customer_id": customer["customer_id"],
            "policy_type": "HEALTH",
            "coverage_amount": "100000",
            "premium_amount": "1000",
            "start_date": str(date.today() - timedelta(days=100)),
            "expiry_date": str(date.today() + timedelta(days=20)),
        },
    ).json()
    renewal = Renewal(
        renewal_id="55555555-5555-4555-8555-555555555555",
        policy_id=policy["policy_id"],
        renewal_cycle=1,
        renewal_status="ACCEPTED",
        proposed_premium=Decimal(1060),
        renewal_start_date=date.today() + timedelta(days=21),
        response_deadline=date.today() + timedelta(days=13),
        workflow_id="renewal-payment-api",
    )

    async def insert_renewal():
        async with client.app.state.test_session_factory() as session:
            session.add(renewal)
            await session.commit()

    asyncio.run(insert_renewal())

    class FakeHandle:
        def __init__(self):
            self.signals = []

        async def signal(self, signal, payload):
            self.signals.append((signal.__name__, payload))

    handle = FakeHandle()

    class FakeClient:
        def get_workflow_handle(self, workflow_id):
            assert workflow_id == renewal.workflow_id
            return handle

    async def fake_temporal_client():
        return FakeClient()

    monkeypatch.setattr(payment_routes, "temporal_client", fake_temporal_client)

    first = client.post("/api/v1/payments", json={"renewal_id": renewal.renewal_id})
    second = client.post("/api/v1/payments", json={"renewal_id": renewal.renewal_id})
    assert first.status_code == second.status_code == 202
    assert first.json()["idempotency_key"] == second.json()["idempotency_key"]
    assert len(handle.signals) == 2
    assert all(signal == "payment_requested" for signal, _ in handle.signals)
