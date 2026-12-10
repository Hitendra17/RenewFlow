import asyncio
import json
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.db.base import Base
from app.db.session import get_session
from app.main import app
from app.models import (
    AgentTask,
    AuditLog,
    Payment,
    Renewal,
    RenewalEvent,
    RenewalNotice,
    RenewalOffer,
    RenewalRecommendation,
)


@pytest.fixture
def client(tmp_path) -> Iterator[TestClient]:
    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'analytics-test.db'}", poolclass=NullPool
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
            "phone": "+1-555-0101",
            "communication_preferences": ["email"],
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def create_policy(client, customer_id: str) -> dict:
    response = client.post(
        "/api/v1/policies",
        json={
            "policy_number": "RF-ANALYTICS-1",
            "customer_id": customer_id,
            "policy_type": "HOME",
            "coverage_amount": "250000",
            "premium_amount": "1000",
            "start_date": (date.today() - timedelta(days=335)).isoformat(),
            "expiry_date": (date.today() + timedelta(days=30)).isoformat(),
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def add_renewal_data(client, policy: dict) -> str:
    renewal_id = "00000000-0000-0000-0000-000000000201"
    previous_id = "00000000-0000-0000-0000-000000000101"
    session_factory = client.app.state.test_session_factory

    async def insert():
        async with session_factory() as session:
            session.add_all(
                [
                    Renewal(
                        renewal_id=previous_id,
                        policy_id=policy["policy_id"],
                        renewal_cycle=1,
                        renewal_status="DECLINED",
                        proposed_premium=Decimal(900),
                        renewal_start_date=date.today() - timedelta(days=365),
                        response_deadline=date.today() - timedelta(days=400),
                    ),
                    Renewal(
                        renewal_id=renewal_id,
                        policy_id=policy["policy_id"],
                        renewal_cycle=2,
                        renewal_status="PENDING",
                        proposed_premium=Decimal(1100),
                        renewal_start_date=date.today() + timedelta(days=31),
                        response_deadline=date.today() + timedelta(days=1),
                    ),
                    RenewalNotice(
                        renewal_id=renewal_id,
                        notification_type="INITIAL",
                        channel="email",
                        delivery_status="FAILED",
                        attempt_count=1,
                        idempotency_key="analytics-notice-1",
                    ),
                    Payment(
                        renewal_id=renewal_id,
                        amount=Decimal(1100),
                        payment_status="UNKNOWN",
                        idempotency_key="analytics-payment-1",
                    ),
                    AgentTask(
                        renewal_id=renewal_id,
                        task_type="CUSTOMER_CALLBACK",
                        task_status="OPEN",
                        due_date=date.today() + timedelta(days=1),
                    ),
                ]
            )
            await session.commit()

    asyncio.run(insert())
    return renewal_id


def test_recommendation_is_explainable_idempotent_and_requires_human_review(client):
    customer = create_customer(client)
    policy = create_policy(client, customer["customer_id"])
    renewal_id = add_renewal_data(client, policy)

    response = client.post(
        "/api/v1/admin/analytics/recommendations/score", json={"policy_id": policy["policy_id"]}
    )
    assert response.status_code == 201, response.text
    recommendation = response.json()
    assert recommendation["risk_band"] == "HIGH"
    assert recommendation["recommendation_type"] == "REVIEW_RETENTION_ADJUSTMENT"
    assert recommendation["suggested_premium"] < recommendation["proposed_premium"]
    assert "not a validated probability" in recommendation["likelihood_label"]
    assert recommendation["explanation"]["decision_boundary"].startswith("A licensed")
    assert "premium_increase" in {
        item["factor"] for item in recommendation["explanation"]["factors"]
    }
    assert "email" not in json.dumps(recommendation["feature_snapshot"])

    repeated = client.post(
        "/api/v1/admin/analytics/recommendations/score", json={"policy_id": policy["policy_id"]}
    )
    assert repeated.status_code == 201
    assert repeated.json()["recommendation_id"] == recommendation["recommendation_id"]

    pending = client.get("/api/v1/admin/analytics/recommendations?review_status=PENDING_REVIEW")
    assert [item["recommendation_id"] for item in pending.json()] == [
        recommendation["recommendation_id"]
    ]

    approved = client.post(
        f"/api/v1/admin/analytics/recommendations/{recommendation['recommendation_id']}/review",
        json={"decision": "APPROVE", "note": "Reviewed by retention lead"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["review_status"] == "APPROVED"

    duplicate_review = client.post(
        f"/api/v1/admin/analytics/recommendations/{recommendation['recommendation_id']}/review",
        json={"decision": "REJECT"},
    )
    assert duplicate_review.status_code == 409

    async def verify_persistence():
        async with client.app.state.test_session_factory() as session:
            stored_renewal = await session.get(Renewal, renewal_id)
            offers = list((await session.scalars(select(RenewalOffer))).all())
            stored = await session.get(RenewalRecommendation, recommendation["recommendation_id"])
            events = list(
                (
                    await session.scalars(
                        select(RenewalEvent).where(RenewalEvent.renewal_id == renewal_id)
                    )
                ).all()
            )
            audit = list(
                (
                    await session.scalars(
                        select(AuditLog).where(
                            AuditLog.entity_type == "RenewalRecommendation",
                            AuditLog.entity_id == recommendation["recommendation_id"],
                        )
                    )
                ).all()
            )
            return stored_renewal, offers, stored, audit, events

    stored_renewal, offers, stored, audit, events = asyncio.run(verify_persistence())
    assert stored_renewal.renewal_status == "OFFERED"
    assert stored_renewal.proposed_premium == Decimal(recommendation["suggested_premium"])
    assert offers[0].offer_status == "OFFERED"
    assert stored.review_status == "APPROVED"
    assert stored.reviewer_note == "Reviewed by retention lead"
    assert len(audit) == 2
    assert len(events) == 1
    assert events[0].event_type == "RECOMMENDATION_APPROVE"


def test_insights_include_portfolio_and_transparent_agent_priorities(client):
    customer = create_customer(client)
    policy = create_policy(client, customer["customer_id"])
    renewal_id = add_renewal_data(client, policy)
    client.post(
        "/api/v1/admin/analytics/recommendations/score", json={"policy_id": policy["policy_id"]}
    )

    portfolio = client.get("/api/v1/admin/analytics/portfolio")
    assert portfolio.status_code == 200
    summary = portfolio.json()
    assert summary["policy_count"] == 1
    assert summary["renewal_count"] == 2
    assert summary["latest_policy_risk_distribution"]["HIGH"] == 1
    assert summary["recommendations_pending_review"] == 1
    assert summary["premium_change_sample_size"] == 1
    assert summary["workflow_performance"]["completed_renewals"] == 1

    tasks = client.get("/api/v1/admin/analytics/agent-priorities")
    assert tasks.status_code == 200
    assert tasks.json()[0]["renewal_id"] == renewal_id
    assert tasks.json()[0]["priority_score"] >= 35
    assert tasks.json()[0]["automatically_assigned"] is False


def test_modified_offer_requires_positive_amount_and_is_audited(client):
    customer = create_customer(client)
    policy = create_policy(client, customer["customer_id"])
    add_renewal_data(client, policy)
    recommendation = client.post(
        "/api/v1/admin/analytics/recommendations/score", json={"policy_id": policy["policy_id"]}
    ).json()
    path = f"/api/v1/admin/analytics/recommendations/{recommendation['recommendation_id']}/review"

    invalid = client.post(path, json={"decision": "MODIFY", "modified_premium": 0})
    assert invalid.status_code == 422
    updated = client.post(
        path,
        json={"decision": "MODIFY", "modified_premium": "1050.00", "note": "Manual adjustment"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["review_status"] == "MODIFIED"
    assert updated.json()["reviewed_premium"] == 1050


def test_analytics_endpoints_require_an_authorized_role_in_production(client, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "auth_required", True)
    response = client.get("/api/v1/admin/analytics/portfolio")
    assert response.status_code == 401
