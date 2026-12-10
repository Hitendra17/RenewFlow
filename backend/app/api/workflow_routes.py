from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.service import RPCError, RPCStatusCode

from app.api.auth_routes import assert_renewal_access, get_current_user, require_roles
from app.db.session import get_session
from app.models import AgentTask, Renewal, User
from app.temporal.client import temporal_client
from app.temporal.starter import start_renewal_workflow
from app.workflows.renewal import PolicyRenewalWorkflow

router = APIRouter(prefix="/api/v1/renewals")
SessionDep = Annotated[AsyncSession, Depends(get_session)]


class CustomerDecision(BaseModel):
    type: Literal["ACCEPT", "DECLINE", "REQUEST_MODIFICATION", "REQUEST_AGENT_CALLBACK"]
    details: str | None = Field(default=None, max_length=2000)
    signal_id: str = Field(default_factory=lambda: str(uuid4()), max_length=100)


class AgentOutcome(BaseModel):
    type: Literal["REVISED_OFFER", "CUSTOMER_ACCEPTED", "CUSTOMER_DECLINED", "MANUAL_REVIEW"]
    details: str | None = Field(default=None, max_length=2000)
    signal_id: str = Field(default_factory=lambda: str(uuid4()), max_length=100)


@router.post(
    "/{renewal_id}/start",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_roles("ADMIN"))],
)
async def start_workflow(renewal_id: str, session: SessionDep):
    if await session.get(Renewal, renewal_id) is None:
        raise HTTPException(status_code=404, detail="Renewal not found")
    try:
        return await start_renewal_workflow(renewal_id)
    except ConnectionError as exc:
        raise HTTPException(status_code=503, detail="Temporal service unavailable") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(
    "/{renewal_id}/decision",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_roles("ADMIN", "CUSTOMER"))],
)
async def signal_customer_decision(
    renewal_id: str,
    payload: CustomerDecision,
    session: SessionDep,
    user: Annotated[User | None, Depends(get_current_user)],
):
    renewal = await session.get(Renewal, renewal_id)
    if renewal is None:
        raise HTTPException(status_code=404, detail="Renewal not found")
    await assert_renewal_access(renewal_id, user, session)
    if not renewal.workflow_id:
        raise HTTPException(status_code=409, detail="Renewal workflow has not been started")
    client = await temporal_client()
    handle = client.get_workflow_handle(renewal.workflow_id)
    try:
        await handle.signal(PolicyRenewalWorkflow.customer_decision, payload.model_dump())
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
        raise HTTPException(status_code=409, detail="Renewal workflow is no longer active") from exc
    return {
        "renewal_id": renewal_id,
        "workflow_id": renewal.workflow_id,
        "accepted": True,
        "signal_id": payload.signal_id,
    }


@router.post(
    "/{renewal_id}/agent-outcome",
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require_roles("ADMIN", "AGENT"))],
)
async def signal_agent_outcome(
    renewal_id: str,
    payload: AgentOutcome,
    session: SessionDep,
    user: Annotated[User | None, Depends(get_current_user)],
):
    renewal = await session.get(Renewal, renewal_id)
    if renewal is None:
        raise HTTPException(status_code=404, detail="Renewal not found")
    if user and user.role == "AGENT":
        assigned_task = await session.scalar(
            select(AgentTask.task_id).where(
                AgentTask.renewal_id == renewal_id,
                AgentTask.assigned_agent_id == user.user_id,
            )
        )
        if assigned_task is None:
            raise HTTPException(status_code=403, detail="No agent task is assigned to this user")
    if not renewal.workflow_id:
        raise HTTPException(status_code=409, detail="Renewal workflow has not been started")
    client = await temporal_client()
    handle = client.get_workflow_handle(renewal.workflow_id)
    try:
        await handle.signal(PolicyRenewalWorkflow.agent_outcome, payload.model_dump())
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
        raise HTTPException(status_code=409, detail="Renewal workflow is no longer active") from exc
    return {
        "renewal_id": renewal_id,
        "workflow_id": renewal.workflow_id,
        "accepted": True,
        "signal_id": payload.signal_id,
    }


@router.get(
    "/{renewal_id}/workflow",
    dependencies=[Depends(require_roles("ADMIN", "AGENT", "CUSTOMER"))],
)
async def get_workflow_status(
    renewal_id: str,
    session: SessionDep,
    user: Annotated[User | None, Depends(get_current_user)],
):
    renewal = await session.get(Renewal, renewal_id)
    if renewal is None:
        raise HTTPException(status_code=404, detail="Renewal not found")
    await assert_renewal_access(renewal_id, user, session)
    if not renewal.workflow_id:
        return {"renewal_id": renewal_id, "status": "NOT_STARTED", "progress": []}
    client = await temporal_client()
    try:
        state = await client.get_workflow_handle(renewal.workflow_id).query(
            PolicyRenewalWorkflow.current_state
        )
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            raise
        return {
            "renewal_id": renewal_id,
            "workflow_id": renewal.workflow_id,
            "status": "CLOSED",
            "progress": [],
        }
    return {"renewal_id": renewal_id, "workflow_id": renewal.workflow_id, **state}
