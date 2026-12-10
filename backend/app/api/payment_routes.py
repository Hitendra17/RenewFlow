from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.service import RPCError, RPCStatusCode

from app.api.auth_routes import assert_renewal_access, get_current_user, require_roles
from app.db.session import get_session
from app.models import Payment, Renewal, User
from app.schemas.payment import PaymentRead, PaymentRequest
from app.temporal.client import temporal_client
from app.workflows.renewal import PolicyRenewalWorkflow

router = APIRouter(prefix="/api/v1/payments")
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_roles("ADMIN", "CUSTOMER"))],
)
async def request_payment(
    payload: PaymentRequest,
    session: SessionDep,
    user: Annotated[User | None, Depends(get_current_user)],
):
    renewal = await session.get(Renewal, payload.renewal_id)
    if renewal is None:
        raise HTTPException(status_code=404, detail="Renewal not found")
    await assert_renewal_access(renewal.renewal_id, user, session)
    if renewal.renewal_status != "ACCEPTED":
        raise HTTPException(
            status_code=409, detail="Customer must accept the renewal before payment"
        )
    if not renewal.workflow_id:
        raise HTTPException(status_code=409, detail="Renewal workflow has not been started")
    idempotency_key = f"renewal:{renewal.renewal_id}:premium:v1"
    client = await temporal_client()
    try:
        await client.get_workflow_handle(renewal.workflow_id).signal(
            PolicyRenewalWorkflow.payment_requested,
            {"idempotency_key": idempotency_key},
        )
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
        raise HTTPException(status_code=409, detail="Renewal workflow is no longer active") from exc
    payment = await session.scalar(
        select(Payment).where(Payment.idempotency_key == idempotency_key)
    )
    return {
        "renewal_id": renewal.renewal_id,
        "payment_id": payment.payment_id if payment else None,
        "idempotency_key": idempotency_key,
        "status": payment.payment_status if payment else "REQUESTED",
    }


@router.get(
    "/{payment_id}",
    response_model=PaymentRead,
    dependencies=[Depends(require_roles("ADMIN", "CUSTOMER"))],
)
async def get_payment(
    payment_id: str,
    session: SessionDep,
    user: Annotated[User | None, Depends(get_current_user)],
):
    payment = await session.get(Payment, payment_id)
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found")
    await assert_renewal_access(payment.renewal_id, user, session)
    return payment
