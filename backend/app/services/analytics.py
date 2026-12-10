import hashlib
import json
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from statistics import median
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AgentTask,
    AuditLog,
    Payment,
    Policy,
    Renewal,
    RenewalEvent,
    RenewalNotice,
    RenewalOffer,
    RenewalRecommendation,
)

MODEL_VERSION = "rules-v1"
TERMINAL_RENEWAL_STATUSES = {"RENEWED", "DECLINED", "EXPIRED", "CANCELLED"}
OPEN_TASK_STATUSES = {"OPEN", "IN_PROGRESS", "ESCALATED"}
RECOMMENDABLE_RENEWAL_STATUSES = {"PENDING", "OFFERED", "MANUAL_REVIEW"}


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _recommendation_dict(record: RenewalRecommendation) -> dict[str, Any]:
    return {
        "recommendation_id": record.recommendation_id,
        "policy_id": record.policy_id,
        "renewal_id": record.renewal_id,
        "model_version": record.model_version,
        "risk_score": record.risk_score,
        "risk_band": _risk_band(record.risk_score),
        "churn_likelihood": float(record.churn_likelihood),
        "likelihood_label": "uncalibrated heuristic indicator; not a validated probability",
        "premium_change_percent": float(record.premium_change_percent),
        "current_premium": float(record.current_premium),
        "proposed_premium": float(record.proposed_premium),
        "suggested_premium": float(record.suggested_premium),
        "reviewed_premium": float(record.reviewed_premium)
        if record.reviewed_premium is not None
        else None,
        "recommendation_type": record.recommendation_type,
        "feature_snapshot": json.loads(record.feature_snapshot_json),
        "explanation": json.loads(record.explanation_json),
        "review_status": record.review_status,
        "reviewer_id": record.reviewer_id,
        "reviewer_note": record.reviewer_note,
        "reviewed_at": record.reviewed_at,
        "created_at": record.created_at,
    }


def _risk_band(score: int) -> str:
    return "HIGH" if score >= 65 else "MEDIUM" if score >= 35 else "LOW"


def _make_snapshot(
    policy: Policy,
    renewal: Renewal,
    notices: list[RenewalNotice],
    payments: list[Payment],
    prior_renewals: list[Renewal],
    tasks: list[AgentTask],
    as_of: date,
) -> tuple[dict[str, Any], dict[str, Any]]:
    current_premium = Decimal(policy.premium_amount)
    proposed_premium = Decimal(renewal.proposed_premium)
    premium_change = (
        (proposed_premium - current_premium) / current_premium * Decimal(100)
        if current_premium > 0
        else Decimal(0)
    )
    days_to_deadline = (renewal.response_deadline - as_of).days
    failed_notices = sum(1 for notice in notices if notice.delivery_status == "FAILED")
    payment_issues = sum(
        1 for payment in payments if payment.payment_status in {"DECLINED", "FAILED", "UNKNOWN"}
    )
    prior_nonrenewals = sum(
        1 for item in prior_renewals if item.renewal_status in {"DECLINED", "EXPIRED", "CANCELLED"}
    )
    open_tasks = sum(1 for task in tasks if task.task_status in OPEN_TASK_STATUSES)

    factors: list[dict[str, Any]] = []

    def factor(name: str, points: int, detail: str, observed: Any) -> None:
        if points:
            factors.append(
                {"factor": name, "points": points, "detail": detail, "observed": observed}
            )

    factor("baseline", 10, "A small baseline supports triage across the active renewal book.", 10)
    increase = float(premium_change)
    if increase > 20:
        factor(
            "premium_increase",
            30,
            "Proposed premium is more than 20% above current premium.",
            round(increase, 2),
        )
    elif increase > 10:
        factor(
            "premium_increase",
            22,
            "Proposed premium is 10–20% above current premium.",
            round(increase, 2),
        )
    elif increase > 5:
        factor(
            "premium_increase",
            14,
            "Proposed premium is 5–10% above current premium.",
            round(increase, 2),
        )
    elif increase > 0:
        factor(
            "premium_increase", 7, "Proposed premium is above current premium.", round(increase, 2)
        )
    factor(
        "notice_delivery_failures",
        min(20, failed_notices * 10),
        "Failed renewal notices may leave the customer without renewal information.",
        failed_notices,
    )
    factor(
        "prior_nonrenewals",
        min(25, prior_nonrenewals * 15),
        "A prior declined, expired, or cancelled renewal is a follow-up signal.",
        prior_nonrenewals,
    )
    factor(
        "payment_issues",
        min(15, payment_issues * 7),
        "A declined, failed, or uncertain payment may need service follow-up.",
        payment_issues,
    )
    if renewal.renewal_status in RECOMMENDABLE_RENEWAL_STATUSES:
        deadline_points = 25 if days_to_deadline < 0 else 18 if days_to_deadline <= 14 else 0
        factor(
            "response_deadline",
            deadline_points,
            "An unanswered renewal is overdue or approaching its response deadline.",
            {"days_remaining": days_to_deadline, "status": renewal.renewal_status},
        )
    factor(
        "open_service_tasks",
        min(10, open_tasks * 5),
        "Open agent tasks indicate customer service work is still in progress.",
        open_tasks,
    )

    score = min(100, sum(item["points"] for item in factors))
    suggestion = proposed_premium
    recommendation_type = "NO_CHANGE_SUGGESTED"
    if score >= 65 and increase > 0:
        reduction_percent = min(Decimal(3), max(Decimal(0), premium_change))
        suggestion = (proposed_premium * (Decimal(1) - reduction_percent / 100)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        recommendation_type = "REVIEW_RETENTION_ADJUSTMENT"

    features = {
        "premium_change_percent": round(float(premium_change), 4),
        "failed_notice_count": failed_notices,
        "prior_nonrenewal_count": prior_nonrenewals,
        "payment_issue_count": payment_issues,
        "open_service_task_count": open_tasks,
        "days_to_response_deadline": days_to_deadline,
        "renewal_status": renewal.renewal_status,
        "as_of": as_of.isoformat(),
    }
    explanation = {
        "method": "Transparent additive rules. This is an uncalibrated triage indicator, not a trained or validated prediction.",
        "risk_band": _risk_band(score),
        "risk_score": score,
        "factors": factors,
        "recommendation": recommendation_type,
        "suggestion_note": (
            "A capped 3% retention adjustment is suggested for human review. It does not change the policy or issue an offer."
            if recommendation_type == "REVIEW_RETENTION_ADJUSTMENT"
            else "No premium adjustment is suggested by these rules. A reviewer may still choose another action."
        ),
        "decision_boundary": "A licensed or authorized human reviewer must approve any premium offer. The score never makes an underwriting, eligibility, or renewal decision.",
        "excluded_inputs": [
            "customer name",
            "email",
            "phone",
            "age",
            "gender",
            "race",
            "health diagnosis",
            "postal address",
        ],
    }
    return features, {**explanation, "suggested_premium": str(suggestion)}


async def score_policy(
    session: AsyncSession,
    policy_id: str,
    renewal_id: str | None,
    actor_id: str | None,
    as_of: date | None = None,
) -> dict[str, Any]:
    policy = await session.get(Policy, policy_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Policy not found")
    if policy.policy_status != "ACTIVE":
        raise HTTPException(status_code=409, detail="Recommendations require an active policy")
    query = select(Renewal).where(Renewal.policy_id == policy_id)
    if renewal_id:
        query = query.where(Renewal.renewal_id == renewal_id)
    else:
        query = query.where(~Renewal.renewal_status.in_(TERMINAL_RENEWAL_STATUSES)).order_by(
            Renewal.renewal_cycle.desc()
        )
    renewal = await session.scalar(query.limit(1))
    if renewal is None:
        raise HTTPException(status_code=404, detail="No active renewal found for this policy")
    if renewal.policy_id != policy_id:
        raise HTTPException(status_code=422, detail="Renewal does not belong to the policy")
    if renewal.renewal_status not in RECOMMENDABLE_RENEWAL_STATUSES:
        raise HTTPException(
            status_code=409, detail="Recommendations require a pending renewal decision"
        )

    notices = list(
        (
            await session.scalars(
                select(RenewalNotice).where(RenewalNotice.renewal_id == renewal.renewal_id)
            )
        ).all()
    )
    payments = list(
        (
            await session.scalars(select(Payment).where(Payment.renewal_id == renewal.renewal_id))
        ).all()
    )
    tasks = list(
        (
            await session.scalars(
                select(AgentTask).where(AgentTask.renewal_id == renewal.renewal_id)
            )
        ).all()
    )
    prior_renewals = list(
        (
            await session.scalars(
                select(Renewal).where(
                    Renewal.policy_id == policy_id, Renewal.renewal_cycle < renewal.renewal_cycle
                )
            )
        ).all()
    )
    features, explanation = _make_snapshot(
        policy, renewal, notices, payments, prior_renewals, tasks, as_of or date.today()
    )
    fingerprint = hashlib.sha256(
        _json(
            {
                "model": MODEL_VERSION,
                "features": features,
                "current_premium": str(policy.premium_amount),
                "proposed_premium": str(renewal.proposed_premium),
            }
        ).encode()
    ).hexdigest()
    existing = await session.scalar(
        select(RenewalRecommendation).where(
            RenewalRecommendation.renewal_id == renewal.renewal_id,
            RenewalRecommendation.input_fingerprint == fingerprint,
        )
    )
    if existing:
        return _recommendation_dict(existing)

    premium_change = Decimal(str(features["premium_change_percent"]))
    risk_score = int(explanation["risk_score"])
    record = RenewalRecommendation(
        policy_id=policy_id,
        renewal_id=renewal.renewal_id,
        model_version=MODEL_VERSION,
        input_fingerprint=fingerprint,
        risk_score=risk_score,
        churn_likelihood=Decimal(risk_score) / Decimal(100),
        premium_change_percent=premium_change,
        current_premium=policy.premium_amount,
        proposed_premium=renewal.proposed_premium,
        suggested_premium=Decimal(explanation["suggested_premium"]),
        recommendation_type=explanation["recommendation"],
        feature_snapshot_json=_json(features),
        explanation_json=_json(explanation),
    )
    session.add(record)
    try:
        await session.flush()
        session.add(
            AuditLog(
                actor_id=actor_id,
                action="ANALYTICS_RECOMMENDATION_CREATED",
                entity_type="RenewalRecommendation",
                entity_id=record.recommendation_id,
                metadata_json=_json(
                    {
                        "policy_id": policy_id,
                        "renewal_id": renewal.renewal_id,
                        "model_version": MODEL_VERSION,
                        "risk_score": risk_score,
                        "recommendation_type": record.recommendation_type,
                    }
                ),
            )
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await session.scalar(
            select(RenewalRecommendation).where(
                RenewalRecommendation.renewal_id == renewal.renewal_id,
                RenewalRecommendation.input_fingerprint == fingerprint,
            )
        )
        if existing is None:
            raise
        return _recommendation_dict(existing)
    await session.refresh(record)
    return _recommendation_dict(record)


async def list_recommendations(
    session: AsyncSession, review_status: str | None, limit: int
) -> list[dict[str, Any]]:
    query = select(RenewalRecommendation)
    if review_status:
        query = query.where(RenewalRecommendation.review_status == review_status.upper())
    if review_status == "PENDING_REVIEW":
        query = query.join(Renewal, Renewal.renewal_id == RenewalRecommendation.renewal_id).where(
            Renewal.renewal_status.in_(RECOMMENDABLE_RENEWAL_STATUSES)
        )
    query = query.order_by(RenewalRecommendation.created_at.desc()).limit(limit)
    records = (await session.scalars(query)).all()
    return [_recommendation_dict(record) for record in records]


async def review_recommendation(
    session: AsyncSession,
    recommendation_id: str,
    decision: str,
    actor_id: str | None,
    note: str | None,
    modified_premium: Decimal | None,
) -> dict[str, Any]:
    record = await session.get(RenewalRecommendation, recommendation_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Recommendation not found")
    if record.review_status != "PENDING_REVIEW":
        raise HTTPException(status_code=409, detail="Recommendation has already been reviewed")
    decision = decision.upper()
    if decision not in {"APPROVE", "REJECT", "MODIFY"}:
        raise HTTPException(status_code=422, detail="Decision must be APPROVE, REJECT, or MODIFY")
    if decision == "MODIFY" and (modified_premium is None or modified_premium <= 0):
        raise HTTPException(status_code=422, detail="A positive modified_premium is required")
    if decision != "MODIFY" and modified_premium is not None:
        raise HTTPException(status_code=422, detail="modified_premium is only valid for MODIFY")

    renewal = await session.get(Renewal, record.renewal_id)
    if renewal is None or renewal.renewal_status not in RECOMMENDABLE_RENEWAL_STATUSES:
        raise HTTPException(
            status_code=409, detail="The renewal is no longer open for offer review"
        )
    record.reviewer_id = actor_id
    record.reviewer_note = note
    record.reviewed_at = datetime.now(UTC)
    if decision == "REJECT":
        record.review_status = "REJECTED"
        applied_premium = None
    else:
        applied_premium = (
            modified_premium if decision == "MODIFY" else Decimal(record.suggested_premium)
        )
        record.review_status = "MODIFIED" if decision == "MODIFY" else "APPROVED"
        record.reviewed_premium = applied_premium
        next_version = (
            await session.scalar(
                select(func.max(RenewalOffer.offer_version)).where(
                    RenewalOffer.renewal_id == renewal.renewal_id
                )
            )
            or 0
        ) + 1
        session.add(
            RenewalOffer(
                renewal_id=renewal.renewal_id,
                premium_amount=applied_premium,
                coverage_details=f"Human-reviewed recommendation {record.recommendation_id}",
                offer_version=next_version,
                offer_status="OFFERED",
            )
        )
        renewal.proposed_premium = applied_premium
        if renewal.renewal_status == "PENDING":
            renewal.renewal_status = "OFFERED"

    session.add(
        AuditLog(
            actor_id=actor_id,
            action={
                "APPROVE": "ANALYTICS_RECOMMENDATION_APPROVED",
                "REJECT": "ANALYTICS_RECOMMENDATION_REJECTED",
                "MODIFY": "ANALYTICS_RECOMMENDATION_MODIFIED",
            }[decision],
            entity_type="RenewalRecommendation",
            entity_id=record.recommendation_id,
            metadata_json=_json(
                {
                    "decision": decision,
                    "renewal_id": record.renewal_id,
                    "applied_premium": str(applied_premium)
                    if applied_premium is not None
                    else None,
                    "reviewer_note": note,
                }
            ),
        )
    )
    session.add(
        RenewalEvent(
            renewal_id=record.renewal_id,
            event_type=f"RECOMMENDATION_{decision}",
            event_key=f"{record.recommendation_id}:human-review:{decision}",
            event_payload=_json(
                {
                    "recommendation_id": record.recommendation_id,
                    "review_status": record.review_status,
                    "reviewer_id": actor_id,
                    "applied_premium": str(applied_premium)
                    if applied_premium is not None
                    else None,
                    "reviewer_note": note,
                }
            ),
        )
    )
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(
            status_code=409, detail="The recommendation was reviewed concurrently"
        ) from exc
    await session.refresh(record)
    return _recommendation_dict(record)


async def portfolio_analytics(session: AsyncSession) -> dict[str, Any]:
    policies = (await session.scalars(select(Policy))).all()
    renewals = (await session.scalars(select(Renewal))).all()
    recommendations = (
        await session.scalars(
            select(RenewalRecommendation).order_by(
                RenewalRecommendation.created_at.desc(), RenewalRecommendation.recommendation_id
            )
        )
    ).all()
    tasks = (await session.scalars(select(AgentTask))).all()
    by_status: dict[str, int] = {}
    for renewal in renewals:
        by_status[renewal.renewal_status] = by_status.get(renewal.renewal_status, 0) + 1
    latest_by_policy: dict[str, RenewalRecommendation] = {}
    for item in recommendations:
        latest_by_policy.setdefault(item.policy_id, item)
    risk_distribution = {"LOW": 0, "MEDIUM": 0, "HIGH": 0}
    for item in latest_by_policy.values():
        risk_distribution[_risk_band(item.risk_score)] += 1

    changes = [float(item.premium_change_percent) for item in latest_by_policy.values()]
    durations = [
        max(0.0, (item.updated_at - item.created_at).total_seconds() / 86400)
        for item in renewals
        if item.renewal_status in TERMINAL_RENEWAL_STATUSES
        and item.updated_at is not None
        and item.created_at is not None
    ]
    tasks_by_type: dict[str, int] = {}
    for task in tasks:
        if task.task_status in OPEN_TASK_STATUSES:
            tasks_by_type[task.task_type] = tasks_by_type.get(task.task_type, 0) + 1
    closed_count = sum(by_status.get(status, 0) for status in ("RENEWED", "DECLINED", "EXPIRED"))
    renewed = by_status.get("RENEWED", 0)
    active_renewal_ids = {
        item.renewal_id
        for item in renewals
        if item.renewal_status in RECOMMENDABLE_RENEWAL_STATUSES
    }
    pending_reviews = sum(
        1
        for item in recommendations
        if item.review_status == "PENDING_REVIEW" and item.renewal_id in active_renewal_ids
    )
    return {
        "as_of": date.today().isoformat(),
        "policy_count": len(policies),
        "renewal_count": len(renewals),
        "renewal_status_counts": by_status,
        "renewal_conversion_rate": round(renewed / closed_count, 4) if closed_count else 0,
        "premium_change_average_percent": round(sum(changes) / len(changes), 2) if changes else 0,
        "premium_change_sample_size": len(changes),
        "latest_policy_risk_distribution": risk_distribution,
        "recommendations_pending_review": pending_reviews,
        "workflow_performance": {
            "completed_renewals": len(durations),
            "median_days_to_terminal_status": round(median(durations), 2) if durations else None,
        },
        "open_agent_tasks_by_type": tasks_by_type,
        "interpretation": "Portfolio indicators describe recorded RenewFlow data. They are operational summaries, not forecasts of insurer profitability or customer eligibility.",
    }


async def agent_priorities(session: AsyncSession, limit: int) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(AgentTask, Renewal, Policy)
            .join(Renewal, AgentTask.renewal_id == Renewal.renewal_id)
            .join(Policy, Renewal.policy_id == Policy.policy_id)
            .where(AgentTask.task_status.in_(OPEN_TASK_STATUSES))
            .order_by(AgentTask.due_date, AgentTask.created_at)
        )
    ).all()
    today = date.today()
    prioritized: list[dict[str, Any]] = []
    for task, renewal, policy in rows:
        days_overdue = max(0, (today - task.due_date).days)
        points = 40 if days_overdue else 20 if (task.due_date - today).days <= 2 else 0
        reasons = []
        if days_overdue:
            reasons.append(f"Task is {days_overdue} day(s) overdue")
        elif (task.due_date - today).days <= 2:
            reasons.append("Task is due within two days")
        if task.task_status == "ESCALATED":
            points += 20
            reasons.append("Task is escalated")
        if task.task_type in {"PAYMENT_RECONCILIATION", "PAYMENT_DECLINED"}:
            points += 20
            reasons.append("Payment needs agent attention")
        elif task.task_type in {"CUSTOMER_CALLBACK", "MODIFICATION_REVIEW"}:
            points += 15
            reasons.append("Customer requested follow-up")
        prioritized.append(
            {
                "task_id": task.task_id,
                "renewal_id": renewal.renewal_id,
                "policy_id": policy.policy_id,
                "policy_number": policy.policy_number,
                "task_type": task.task_type,
                "task_status": task.task_status,
                "assigned_agent_id": task.assigned_agent_id,
                "due_date": task.due_date,
                "priority_score": min(100, points),
                "priority_reasons": reasons or ["Routine service task"],
                "automatically_assigned": False,
            }
        )
    prioritized.sort(key=lambda item: (-item["priority_score"], item["due_date"], item["task_id"]))
    return prioritized[:limit]
