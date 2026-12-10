from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def new_id() -> str:
    return str(uuid4())


class Customer(Base):
    __tablename__ = "customers"
    customer_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    communication_preferences: Mapped[str] = mapped_column(String(200), default="email")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    policies: Mapped[list["Policy"]] = relationship(back_populates="customer")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('ADMIN', 'AGENT', 'CUSTOMER')", name="ck_user_role"),
        UniqueConstraint("email", name="uq_user_email"),
    )
    user_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    email: Mapped[str] = mapped_column(String(254), index=True)
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(20), index=True)
    customer_id: Mapped[str | None] = mapped_column(
        ForeignKey("customers.customer_id"), unique=True, nullable=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=True
    )


class Policy(Base):
    __tablename__ = "policies"
    policy_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    policy_number: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.customer_id"), index=True)
    policy_type: Mapped[str] = mapped_column(String(40))
    coverage_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    premium_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    start_date: Mapped[date] = mapped_column(Date)
    expiry_date: Mapped[date] = mapped_column(Date, index=True)
    policy_status: Mapped[str] = mapped_column(String(20), default="ACTIVE", index=True)
    auto_renew_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    customer: Mapped[Customer] = relationship(back_populates="policies")
    renewals: Mapped[list["Renewal"]] = relationship(back_populates="policy")


class Renewal(Base):
    __tablename__ = "renewals"
    __table_args__ = (
        UniqueConstraint("policy_id", "renewal_cycle", name="uq_renewal_policy_cycle"),
        Index("ix_renewal_status_deadline", "renewal_status", "response_deadline"),
        Index(
            "uq_renewal_workflow_id",
            "workflow_id",
            unique=True,
            mssql_where=text("workflow_id IS NOT NULL"),
            sqlite_where=text("workflow_id IS NOT NULL"),
        ),
    )
    renewal_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    policy_id: Mapped[str] = mapped_column(ForeignKey("policies.policy_id"), index=True)
    renewal_cycle: Mapped[int] = mapped_column(Integer)
    renewal_status: Mapped[str] = mapped_column(String(30), default="PENDING", index=True)
    proposed_premium: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    renewal_start_date: Mapped[date] = mapped_column(Date)
    response_deadline: Mapped[date] = mapped_column(Date, index=True)
    workflow_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
    policy: Mapped[Policy] = relationship(back_populates="renewals")
    offers: Mapped[list["RenewalOffer"]] = relationship(back_populates="renewal")


class RenewalOffer(Base):
    __tablename__ = "renewal_offers"
    __table_args__ = (UniqueConstraint("renewal_id", "offer_version", name="uq_offer_version"),)
    offer_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    renewal_id: Mapped[str] = mapped_column(ForeignKey("renewals.renewal_id"), index=True)
    premium_amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    coverage_details: Mapped[str] = mapped_column(Text)
    offer_version: Mapped[int] = mapped_column(Integer, default=1)
    offer_status: Mapped[str] = mapped_column(String(20), default="OFFERED")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    renewal: Mapped[Renewal] = relationship(back_populates="offers")


class RenewalRecommendation(Base):
    __tablename__ = "renewal_recommendations"
    __table_args__ = (
        UniqueConstraint("renewal_id", "input_fingerprint", name="uq_recommendation_snapshot"),
        CheckConstraint("risk_score >= 0 AND risk_score <= 100", name="ck_recommendation_score"),
        CheckConstraint(
            "churn_likelihood >= 0 AND churn_likelihood <= 1",
            name="ck_recommendation_likelihood",
        ),
        CheckConstraint(
            "review_status IN ('PENDING_REVIEW', 'APPROVED', 'REJECTED', 'MODIFIED')",
            name="ck_recommendation_review_status",
        ),
        Index("ix_recommendation_review_created", "review_status", "created_at"),
        Index("ix_recommendation_policy_created", "policy_id", "created_at"),
    )
    recommendation_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    policy_id: Mapped[str] = mapped_column(ForeignKey("policies.policy_id"))
    renewal_id: Mapped[str] = mapped_column(ForeignKey("renewals.renewal_id"))
    model_version: Mapped[str] = mapped_column(String(50), default="rules-v1")
    input_fingerprint: Mapped[str] = mapped_column(String(64))
    risk_score: Mapped[int] = mapped_column(Integer)
    churn_likelihood: Mapped[Decimal] = mapped_column(Numeric(5, 4))
    premium_change_percent: Mapped[Decimal] = mapped_column(Numeric(9, 4))
    current_premium: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    proposed_premium: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    suggested_premium: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    reviewed_premium: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    recommendation_type: Mapped[str] = mapped_column(String(40))
    feature_snapshot_json: Mapped[str] = mapped_column(Text)
    explanation_json: Mapped[str] = mapped_column(Text)
    review_status: Mapped[str] = mapped_column(String(30), default="PENDING_REVIEW")
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.user_id"), nullable=True)
    reviewer_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RenewalNotice(Base):
    __tablename__ = "renewal_notices"
    notice_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    renewal_id: Mapped[str] = mapped_column(ForeignKey("renewals.renewal_id"), index=True)
    notification_type: Mapped[str] = mapped_column(String(30))
    channel: Mapped[str] = mapped_column(String(20))
    delivery_status: Mapped[str] = mapped_column(String(20), default="QUEUED", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)


class Payment(Base):
    __tablename__ = "payments"
    payment_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    renewal_id: Mapped[str] = mapped_column(ForeignKey("renewals.renewal_id"), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    payment_status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)
    verification_attempts: Mapped[int] = mapped_column(Integer, default=0)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    gateway_reference: Mapped[str | None] = mapped_column(String(200), nullable=True)
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgentTask(Base):
    __tablename__ = "agent_tasks"
    __table_args__ = (
        Index(
            "uq_agent_task_idempotency",
            "idempotency_key",
            unique=True,
            mssql_where=text("idempotency_key IS NOT NULL"),
            sqlite_where=text("idempotency_key IS NOT NULL"),
        ),
    )
    task_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    renewal_id: Mapped[str] = mapped_column(ForeignKey("renewals.renewal_id"), index=True)
    assigned_agent_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    task_type: Mapped[str] = mapped_column(String(40))
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    task_status: Mapped[str] = mapped_column(String(20), default="OPEN", index=True)
    due_date: Mapped[date] = mapped_column(Date)
    resolution: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class RenewalEvent(Base):
    __tablename__ = "renewal_events"
    __table_args__ = (
        Index(
            "uq_renewal_event_idempotency",
            "event_key",
            unique=True,
            mssql_where=text("event_key IS NOT NULL"),
            sqlite_where=text("event_key IS NOT NULL"),
        ),
    )
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    renewal_id: Mapped[str] = mapped_column(ForeignKey("renewals.renewal_id"), index=True)
    event_type: Mapped[str] = mapped_column(String(50))
    event_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    event_payload: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AuditLog(Base):
    __tablename__ = "audit_logs"
    audit_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(100))
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[str] = mapped_column(String(36), index=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
