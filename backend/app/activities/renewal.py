"""Database activities for renewal orchestration; every write has a stable idempotency key."""

import json
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from temporalio import activity

from app.core.config import settings
from app.db.session import SessionFactory
from app.integrations.notifications.providers import NotificationMessage, get_provider
from app.integrations.payments.gateway import GatewayTimeoutError, get_payment_gateway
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


def _event(session, renewal_id: str, event_type: str, key: str, payload: dict) -> None:
    session.add(
        RenewalEvent(
            renewal_id=renewal_id,
            event_type=event_type,
            event_key=key,
            event_payload=json.dumps(payload, default=str),
        )
    )


async def _event_exists(session, key: str) -> bool:
    return (
        await session.scalar(select(RenewalEvent.event_id).where(RenewalEvent.event_key == key))
        is not None
    )


@activity.defn
async def prepare_renewal(renewal_id: str) -> dict:
    """Validate business eligibility and persist a deterministic version-1 renewal offer."""
    async with SessionFactory() as session:
        renewal = await session.get(Renewal, renewal_id)
        if renewal is None:
            raise ValueError(f"Renewal {renewal_id} does not exist")
        policy = await session.get(Policy, renewal.policy_id)
        if policy is None:
            return {
                "eligible": False,
                "reason": "POLICY_NOT_FOUND",
                "days_until_expiry": 0,
                "days_until_deadline": 0,
            }
        days_left = (policy.expiry_date - date.today()).days
        reason = None
        if policy.policy_status != "ACTIVE":
            reason = "POLICY_NOT_ACTIVE"
        elif days_left < 0:
            reason = "POLICY_EXPIRED"
        elif renewal.renewal_status not in {"PENDING", "OFFERED"}:
            reason = "RENEWAL_NOT_OPEN"
        if reason:
            if not await _event_exists(session, f"{renewal_id}:eligibility-rejected"):
                _event(
                    session,
                    renewal_id,
                    "ELIGIBILITY_REJECTED",
                    f"{renewal_id}:eligibility-rejected",
                    {"reason": reason},
                )
                await session.commit()
            return {
                "eligible": False,
                "reason": reason,
                "days_until_expiry": max(days_left, 0),
                "days_until_deadline": 0,
            }

        offer = await session.scalar(
            select(RenewalOffer).where(
                RenewalOffer.renewal_id == renewal_id, RenewalOffer.offer_version == 1
            )
        )
        if offer is None:
            # Demonstration rating rule: 6% renewal uplift, rounded to the nearest paise.
            premium = (policy.premium_amount * Decimal("1.06")).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            offer = RenewalOffer(
                renewal_id=renewal_id,
                premium_amount=premium,
                coverage_details=json.dumps(
                    {
                        "policy_type": policy.policy_type,
                        "coverage_amount": str(policy.coverage_amount),
                        "rating_rule": "base_premium_x_1.06",
                    }
                ),
                offer_version=1,
                offer_status="OFFERED",
            )
            session.add(offer)
            renewal.proposed_premium = premium
        renewal.renewal_status = "OFFERED"
        if not await _event_exists(session, f"{renewal_id}:eligibility-verified"):
            _event(
                session,
                renewal_id,
                "ELIGIBILITY_VERIFIED",
                f"{renewal_id}:eligibility-verified",
                {"offer_version": 1},
            )
        await session.commit()
        return {
            "eligible": True,
            "days_until_expiry": max(days_left, 0),
            "expiry_date": policy.expiry_date.isoformat(),
            "days_until_deadline": max((renewal.response_deadline - date.today()).days, 0),
            "premium": str(renewal.proposed_premium),
            "customer_id": policy.customer_id,
        }


@activity.defn
async def record_renewal_event(
    renewal_id: str, event_type: str, payload: dict, event_key: str
) -> None:
    async with SessionFactory() as session:
        if await session.get(Renewal, renewal_id) is None:
            raise ValueError(f"Renewal {renewal_id} does not exist")
        if not await _event_exists(session, event_key):
            _event(session, renewal_id, event_type, event_key, payload)
            await session.commit()


@activity.defn
async def send_renewal_notice(renewal_id: str, notification_type: str) -> None:
    """Deliver to opted-in channels and persist attempts/results idempotently."""
    async with SessionFactory() as session:
        renewal = await session.get(Renewal, renewal_id)
        if renewal is None:
            raise ValueError(f"Renewal {renewal_id} does not exist")
        policy = await session.get(Policy, renewal.policy_id)
        customer = await session.get(Customer, policy.customer_id) if policy else None
        if policy is None or customer is None:
            raise ValueError(f"Customer or policy missing for renewal {renewal_id}")
        preferences = customer.communication_preferences.split(",")
        channels = [channel for channel in preferences if channel in {"email", "sms"}]
        base_key = f"renewal:{renewal_id}:notice:{notification_type}"
        for channel in channels:
            key = f"{base_key}:{channel}"
            notice = await session.scalar(
                select(RenewalNotice).where(RenewalNotice.idempotency_key == key)
            )
            if notice is None:
                notice = RenewalNotice(
                    renewal_id=renewal_id,
                    notification_type=notification_type,
                    channel=channel,
                    delivery_status="QUEUED",
                    idempotency_key=key,
                )
                session.add(notice)
        await session.commit()

        if not channels:
            no_channel_key = f"{renewal_id}:notice-no-channel:{notification_type}"
            if not await _event_exists(session, no_channel_key):
                _event(
                    session,
                    renewal_id,
                    "NOTICE_NO_SUPPORTED_CHANNEL",
                    no_channel_key,
                    {"notification_type": notification_type},
                )
                session.add(
                    AuditLog(
                        action="NOTICE_NO_SUPPORTED_CHANNEL",
                        entity_type="Renewal",
                        entity_id=renewal_id,
                        metadata_json=json.dumps({"notification_type": notification_type}),
                    )
                )
                await session.commit()
            return

        subject = f"Your {policy.policy_type.lower()} policy renewal is ready"
        body = (
            f"Policy {policy.policy_number} expires on {policy.expiry_date.isoformat()}. "
            f"Renewal premium: {renewal.proposed_premium}. Please review your offer at "
            f"{settings.renewal_portal_url}/{renewal_id}. Notice: {notification_type}."
        )
        for channel in channels:
            key = f"{base_key}:{channel}"
            notice = await session.scalar(
                select(RenewalNotice).where(RenewalNotice.idempotency_key == key)
            )
            if notice is None or notice.delivery_status == "SENT":
                continue
            notice.delivery_status = "SENDING"
            notice.attempt_count += 1
            notice.last_error = None
            await session.commit()
            destination = customer.email if channel == "email" else (customer.phone or "")
            if not destination:
                notice.delivery_status = "FAILED"
                notice.last_error = "Missing customer destination"
                _event(
                    session,
                    renewal_id,
                    "NOTICE_DELIVERY_FAILED",
                    f"{key}:failed:{notice.attempt_count}",
                    {"channel": channel, "error": "MISSING_DESTINATION"},
                )
                session.add(
                    AuditLog(
                        action="NOTICE_DELIVERY_FAILED",
                        entity_type="RenewalNotice",
                        entity_id=notice.notice_id,
                        metadata_json=json.dumps(
                            {"channel": channel, "notification_type": notification_type}
                        ),
                    )
                )
                await session.commit()
                continue
            message = NotificationMessage(
                destination=destination,
                subject=subject,
                body=body,
                idempotency_key=key,
            )
            try:
                receipt = await get_provider(channel).send(message)
            except ValueError:
                # Postal preferences have no delivery adapter in this phase; record the failed channel.
                notice.delivery_status = "FAILED"
                notice.last_error = "Unsupported notification channel"
                _event(
                    session,
                    renewal_id,
                    "NOTICE_DELIVERY_FAILED",
                    f"{key}:failed:{notice.attempt_count}",
                    {"channel": channel, "error": "UNSUPPORTED_CHANNEL"},
                )
                session.add(
                    AuditLog(
                        action="NOTICE_DELIVERY_FAILED",
                        entity_type="RenewalNotice",
                        entity_id=notice.notice_id,
                        metadata_json=json.dumps(
                            {"channel": channel, "notification_type": notification_type}
                        ),
                    )
                )
                await session.commit()
                continue
            except Exception as exc:
                notice.delivery_status = "FAILED"
                notice.last_error = f"{type(exc).__name__}: provider delivery failed"
                _event(
                    session,
                    renewal_id,
                    "NOTICE_DELIVERY_FAILED",
                    f"{key}:failed:{notice.attempt_count}",
                    {"channel": channel, "error_type": type(exc).__name__},
                )
                session.add(
                    AuditLog(
                        action="NOTICE_DELIVERY_FAILED",
                        entity_type="RenewalNotice",
                        entity_id=notice.notice_id,
                        metadata_json=json.dumps(
                            {"channel": channel, "notification_type": notification_type}
                        ),
                    )
                )
                await session.commit()
                raise
            notice.delivery_status = receipt.status
            notice.provider_reference = receipt.provider_reference
            notice.sent_at = datetime.now(UTC)
            notice.last_error = None
            _event(
                session,
                renewal_id,
                "NOTICE_DELIVERED",
                f"{key}:delivered",
                {"channel": channel, "provider_reference": receipt.provider_reference},
            )
            session.add(
                AuditLog(
                    action="NOTICE_DELIVERED",
                    entity_type="RenewalNotice",
                    entity_id=notice.notice_id,
                    metadata_json=json.dumps(
                        {"channel": channel, "notification_type": notification_type}
                    ),
                )
            )
            await session.commit()


@activity.defn
async def record_customer_decision(renewal_id: str, decision: dict) -> dict:
    async with SessionFactory() as session:
        renewal = await session.get(Renewal, renewal_id)
        if renewal is None:
            raise ValueError(f"Renewal {renewal_id} does not exist")
        decision_type = str(decision.get("type", "")).upper()
        if decision_type not in {
            "ACCEPT",
            "DECLINE",
            "REQUEST_MODIFICATION",
            "REQUEST_AGENT_CALLBACK",
        }:
            raise ValueError("Unsupported customer decision")
        key = f"{renewal_id}:customer-decision:{decision.get('signal_id', decision_type)}"
        if not await _event_exists(session, key):
            renewal.renewal_status = {"ACCEPT": "ACCEPTED", "DECLINE": "DECLINED"}.get(
                decision_type, "MANUAL_REVIEW"
            )
            _event(session, renewal_id, "CUSTOMER_DECISION", key, decision)
            await session.commit()
        policy = await session.get(Policy, renewal.policy_id)
        return {
            "days_until_expiry": max((policy.expiry_date - date.today()).days, 0) if policy else 0,
            "decision": decision_type,
        }


@activity.defn
async def create_agent_task(renewal_id: str, task_type: str) -> None:
    async with SessionFactory() as session:
        renewal = await session.get(Renewal, renewal_id)
        if renewal is None:
            raise ValueError(f"Renewal {renewal_id} does not exist")
        task_key = f"{renewal_id}:agent-task:{task_type}"
        existing = await session.scalar(
            select(AgentTask.task_id).where(AgentTask.idempotency_key == task_key)
        )
        if existing is None:
            session.add(
                AgentTask(
                    renewal_id=renewal_id,
                    task_type=task_type,
                    idempotency_key=task_key,
                    task_status="OPEN",
                    due_date=date.today() + timedelta(days=1),
                )
            )
        key = f"{renewal_id}:agent-task:{task_type}"
        if not await _event_exists(session, key):
            _event(session, renewal_id, "AGENT_TASK_CREATED", key, {"task_type": task_type})
        await session.commit()


@activity.defn
async def resolve_agent_task(renewal_id: str, outcome: dict) -> None:
    async with SessionFactory() as session:
        renewal = await session.get(Renewal, renewal_id)
        if renewal is None:
            raise ValueError(f"Renewal {renewal_id} does not exist")
        task = await session.scalar(
            select(AgentTask)
            .where(
                AgentTask.renewal_id == renewal_id,
                AgentTask.task_status.in_(["OPEN", "IN_PROGRESS"]),
            )
            .order_by(AgentTask.created_at.desc())
        )
        if task:
            task.task_status = "RESOLVED"
            task.resolution = json.dumps(outcome, default=str)
        outcome_type = str(outcome.get("type", "MANUAL_REVIEW")).upper()
        renewal.renewal_status = {
            "REVISED_OFFER": "OFFERED",
            "CUSTOMER_ACCEPTED": "ACCEPTED",
            "CUSTOMER_DECLINED": "DECLINED",
        }.get(outcome_type, "MANUAL_REVIEW")
        key = (
            f"{renewal_id}:agent-outcome:{outcome.get('signal_id', outcome.get('type', 'unknown'))}"
        )
        if not await _event_exists(session, key):
            _event(session, renewal_id, "AGENT_OUTCOME", key, outcome)
        await session.commit()


@activity.defn
async def initiate_payment(renewal_id: str, idempotency_key: str) -> dict:
    """Create/reuse one gateway transaction for an accepted renewal cycle."""
    async with SessionFactory() as session:
        renewal = await session.get(Renewal, renewal_id)
        if renewal is None:
            raise ValueError(f"Renewal {renewal_id} does not exist")
        existing = await session.scalar(
            select(Payment).where(Payment.idempotency_key == idempotency_key)
        )
        if existing is not None and existing.payment_status in {"SUCCEEDED", "DECLINED"}:
            return {
                "payment_id": existing.payment_id,
                "status": existing.payment_status,
                "idempotency_key": idempotency_key,
            }
        if renewal.renewal_status != "ACCEPTED":
            raise ValueError("Payment can only be initiated for an accepted renewal")
        payment = existing
        if payment is None:
            payment = Payment(
                renewal_id=renewal_id,
                amount=renewal.proposed_premium,
                payment_status="PENDING",
                idempotency_key=idempotency_key,
            )
            session.add(payment)
            await session.flush()
            session.add(
                AuditLog(
                    action="PAYMENT_INITIATED",
                    entity_type="Payment",
                    entity_id=payment.payment_id,
                    metadata_json=json.dumps(
                        {"renewal_id": renewal_id, "amount": str(payment.amount)}
                    ),
                )
            )
        payment.payment_status = "PROCESSING"
        await session.commit()
        payment_id, amount = payment.payment_id, payment.amount

    try:
        result = await get_payment_gateway().initiate(amount, idempotency_key)
    except GatewayTimeoutError:
        result_status, reference, error = (
            "UNKNOWN",
            None,
            "GatewayTimeoutError: transaction outcome is uncertain",
        )
    except Exception as exc:
        async with SessionFactory() as session:
            payment = await session.get(Payment, payment_id)
            if payment:
                payment.payment_status = "UNKNOWN"
                payment.last_error = f"{type(exc).__name__}: gateway request failed"
                await session.commit()
        raise
    else:
        result_status, reference, error = result.status.value, result.reference, None

    async with SessionFactory() as session:
        payment = await session.get(Payment, payment_id)
        if payment:
            payment.payment_status = result_status
            payment.gateway_reference = reference
            payment.last_error = error
            event_key = f"{renewal_id}:payment:{result_status}"
            if not await _event_exists(session, event_key):
                _event(
                    session,
                    renewal_id,
                    f"PAYMENT_{result_status}",
                    event_key,
                    {"payment_id": payment_id, "reference": reference},
                )
                session.add(
                    AuditLog(
                        action=f"PAYMENT_{result_status}",
                        entity_type="Payment",
                        entity_id=payment_id,
                        metadata_json=json.dumps(
                            {"renewal_id": renewal_id, "reference": reference}
                        ),
                    )
                )
            await session.commit()
    return {
        "payment_id": payment_id,
        "status": result_status,
        "idempotency_key": idempotency_key,
        "gateway_reference": reference,
    }


@activity.defn
async def reconcile_payment(payment_id: str) -> dict:
    """Ask the gateway for the final state; a timeout is never treated as a decline."""
    async with SessionFactory() as session:
        payment = await session.get(Payment, payment_id)
        if payment is None:
            raise ValueError(f"Payment {payment_id} does not exist")
        if payment.payment_status in {"SUCCEEDED", "DECLINED"} and payment.verified_at is not None:
            return {"payment_id": payment_id, "status": payment.payment_status}
        idempotency_key, renewal_id = payment.idempotency_key, payment.renewal_id
    try:
        result = await get_payment_gateway().verify(idempotency_key)
        result_status, reference, error = result.status.value, result.reference, None
    except (TimeoutError, ConnectionError, OSError, RuntimeError) as exc:
        result_status, reference, error = (
            "UNKNOWN",
            None,
            f"{type(exc).__name__}: verification failed",
        )

    async with SessionFactory() as session:
        payment = await session.get(Payment, payment_id)
        if payment:
            payment.verification_attempts += 1
            payment.payment_status = result_status
            payment.gateway_reference = reference or payment.gateway_reference
            if error is not None or result_status != "UNKNOWN":
                payment.last_error = error
            if result_status in {"SUCCEEDED", "DECLINED"}:
                payment.verified_at = datetime.now(UTC)
                event_key = f"{renewal_id}:payment:{result_status}"
                if not await _event_exists(session, event_key):
                    _event(
                        session,
                        renewal_id,
                        f"PAYMENT_{result_status}",
                        event_key,
                        {"payment_id": payment_id, "reference": reference, "verified": True},
                    )
                session.add(
                    AuditLog(
                        action=f"PAYMENT_{result_status}_VERIFIED",
                        entity_type="Payment",
                        entity_id=payment_id,
                        metadata_json=json.dumps(
                            {
                                "renewal_id": renewal_id,
                                "verification_attempt": payment.verification_attempts,
                            }
                        ),
                    )
                )
            await session.commit()
    return {
        "payment_id": payment_id,
        "status": result_status,
        "gateway_reference": reference,
        "verification_attempts": payment.verification_attempts if payment else 0,
    }


@activity.defn
async def confirm_renewal_after_payment(payment_id: str) -> dict:
    """Renew policy dates only after a successful status lookup has been persisted."""
    async with SessionFactory() as session:
        payment = await session.get(Payment, payment_id)
        if payment is None:
            raise ValueError(f"Payment {payment_id} does not exist")
        if payment.payment_status != "SUCCEEDED" or payment.verified_at is None:
            raise ValueError("Renewal confirmation requires verified payment success")
        renewal = await session.get(Renewal, payment.renewal_id)
        policy = await session.get(Policy, renewal.policy_id) if renewal else None
        if renewal is None or policy is None:
            raise ValueError("Renewal policy not found")
        if renewal.renewal_status == "RENEWED":
            return {"payment_id": payment_id, "renewal_id": renewal.renewal_id, "status": "RENEWED"}
        duration_days = max((policy.expiry_date - policy.start_date).days, 1)
        policy.start_date = renewal.renewal_start_date
        policy.expiry_date = renewal.renewal_start_date + timedelta(days=duration_days)
        policy.premium_amount = payment.amount
        policy.policy_status = "ACTIVE"
        renewal.renewal_status = "RENEWED"
        _event(
            session,
            renewal.renewal_id,
            "POLICY_RENEWED",
            f"{renewal.renewal_id}:payment-confirmed-renewal",
            {"payment_id": payment_id, "new_expiry_date": policy.expiry_date.isoformat()},
        )
        session.add(
            AuditLog(
                action="POLICY_RENEWED_AFTER_PAYMENT",
                entity_type="Policy",
                entity_id=policy.policy_id,
                metadata_json=json.dumps(
                    {
                        "renewal_id": renewal.renewal_id,
                        "payment_id": payment_id,
                        "new_expiry_date": policy.expiry_date.isoformat(),
                    }
                ),
            )
        )
        await session.commit()
        return {
            "payment_id": payment_id,
            "renewal_id": renewal.renewal_id,
            "status": "RENEWED",
            "new_expiry_date": policy.expiry_date.isoformat(),
        }


@activity.defn
async def escalate_payment(renewal_id: str, payment_id: str, reason: str) -> None:
    """Keep declined/unknown money outcomes in manual review; never renew on uncertainty."""
    async with SessionFactory() as session:
        renewal = await session.get(Renewal, renewal_id)
        payment = await session.get(Payment, payment_id)
        if renewal is None or payment is None:
            raise ValueError("Renewal or payment not found")
        renewal.renewal_status = "MANUAL_REVIEW"
        task_type = "PAYMENT_DECLINED" if reason == "DECLINED" else "PAYMENT_RECONCILIATION"
        task_key = f"{renewal_id}:agent-task:{task_type}"
        existing = await session.scalar(
            select(AgentTask.task_id).where(AgentTask.idempotency_key == task_key)
        )
        if existing is None:
            session.add(
                AgentTask(
                    renewal_id=renewal_id,
                    task_type=task_type,
                    idempotency_key=task_key,
                    task_status="OPEN",
                    due_date=date.today() + timedelta(days=1),
                )
            )
        event_key = f"{renewal_id}:payment-escalated:{reason}"
        if not await _event_exists(session, event_key):
            _event(
                session,
                renewal_id,
                "PAYMENT_ESCALATED",
                event_key,
                {"payment_id": payment_id, "reason": reason},
            )
            session.add(
                AuditLog(
                    action="PAYMENT_ESCALATED",
                    entity_type="Payment",
                    entity_id=payment_id,
                    metadata_json=json.dumps({"renewal_id": renewal_id, "reason": reason}),
                )
            )
        await session.commit()
