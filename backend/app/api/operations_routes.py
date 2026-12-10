from datetime import date
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from temporalio.service import RPCError, RPCStatusCode

from app.api.auth_routes import get_current_user, require_roles
from app.db.session import get_session
from app.models import AgentTask, Payment, Policy, Renewal, User
from app.temporal.client import temporal_client
from app.workflows.renewal import PolicyRenewalWorkflow

router = APIRouter(prefix="/api/v1")
SessionDep = Annotated[AsyncSession, Depends(get_session)]


class TaskResolution(BaseModel):
    type: Literal["REVISED_OFFER", "CUSTOMER_ACCEPTED", "CUSTOMER_DECLINED", "MANUAL_REVIEW"]
    details: str | None = Field(default=None, max_length=2000)
    signal_id: str = Field(default_factory=lambda: str(uuid4()), max_length=100)


@router.get("/agents/tasks", dependencies=[Depends(require_roles("ADMIN", "AGENT"))])
async def list_agent_tasks(
    session: SessionDep,
    user: Annotated[User | None, Depends(get_current_user)],
    task_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=200, ge=1, le=500),
):
    query = (
        select(AgentTask, Renewal, Policy)
        .join(Renewal, AgentTask.renewal_id == Renewal.renewal_id)
        .join(Policy, Renewal.policy_id == Policy.policy_id)
        .order_by(AgentTask.due_date, AgentTask.created_at)
        .limit(limit)
    )
    if task_status:
        query = query.where(AgentTask.task_status == task_status.upper())
    if user and user.role == "AGENT":
        query = query.where(
            or_(AgentTask.assigned_agent_id.is_(None), AgentTask.assigned_agent_id == user.user_id)
        )
    rows = (await session.execute(query)).all()
    return [
        {
            "task_id": task.task_id,
            "renewal_id": task.renewal_id,
            "policy_id": policy.policy_id,
            "policy_number": policy.policy_number,
            "task_type": task.task_type,
            "task_status": task.task_status,
            "due_date": task.due_date,
            "resolution": task.resolution,
            "created_at": task.created_at,
        }
        for task, _, policy in rows
    ]


@router.post(
    "/agents/tasks/{task_id}/resolve", dependencies=[Depends(require_roles("ADMIN", "AGENT"))]
)
async def resolve_agent_task(
    task_id: str,
    payload: TaskResolution,
    session: SessionDep,
    user: Annotated[User | None, Depends(get_current_user)],
):
    task = await session.get(AgentTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Agent task not found")
    if task.task_status not in {"OPEN", "IN_PROGRESS", "ESCALATED"}:
        raise HTTPException(status_code=409, detail="Agent task is already closed")
    if user and user.role == "AGENT" and task.assigned_agent_id not in {None, user.user_id}:
        raise HTTPException(status_code=403, detail="Task is assigned to another agent")
    if user and user.role == "AGENT" and task.assigned_agent_id is None:
        task.assigned_agent_id = user.user_id
    renewal = await session.get(Renewal, task.renewal_id)
    task.task_status = "RESOLVED"
    task.resolution = payload.model_dump_json()
    await session.commit()
    signal_sent = False
    if renewal and renewal.workflow_id:
        client = await temporal_client()
        try:
            await client.get_workflow_handle(renewal.workflow_id).signal(
                PolicyRenewalWorkflow.agent_outcome, payload.model_dump()
            )
            signal_sent = True
        except RPCError as exc:
            if exc.status != RPCStatusCode.NOT_FOUND:
                raise
    return {"task_id": task_id, "task_status": task.task_status, "signal_sent": signal_sent}


@router.post(
    "/agents/tasks/{task_id}/escalate", dependencies=[Depends(require_roles("ADMIN", "AGENT"))]
)
async def escalate_agent_task(
    task_id: str,
    session: SessionDep,
    user: Annotated[User | None, Depends(get_current_user)],
):
    task = await session.get(AgentTask, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Agent task not found")
    if task.task_status not in {"OPEN", "IN_PROGRESS"}:
        raise HTTPException(status_code=409, detail="Agent task is already closed")
    if user and user.role == "AGENT" and task.assigned_agent_id not in {None, user.user_id}:
        raise HTTPException(status_code=403, detail="Task is assigned to another agent")
    if user and user.role == "AGENT" and task.assigned_agent_id is None:
        task.assigned_agent_id = user.user_id
    task.task_status = "ESCALATED"
    await session.commit()
    return {"task_id": task_id, "task_status": task.task_status}


@router.get("/payments", dependencies=[Depends(require_roles("ADMIN"))])
async def list_payments(
    session: SessionDep,
    payment_status: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
):
    query = select(Payment).order_by(Payment.created_at.desc()).limit(limit)
    if payment_status:
        query = query.where(Payment.payment_status == payment_status.upper())
    rows = (await session.scalars(query)).all()
    return [
        {
            "payment_id": p.payment_id,
            "renewal_id": p.renewal_id,
            "amount": p.amount,
            "payment_status": p.payment_status,
            "verification_attempts": p.verification_attempts,
            "verified_at": p.verified_at,
            "gateway_reference": p.gateway_reference,
            "created_at": p.created_at,
        }
        for p in rows
    ]


@router.get("/admin/workflows", dependencies=[Depends(require_roles("ADMIN", "AGENT"))])
async def list_workflows(session: SessionDep, limit: int = Query(default=200, ge=1, le=500)):
    query = (
        select(Renewal, Policy)
        .join(Policy, Renewal.policy_id == Policy.policy_id)
        .order_by(Renewal.updated_at.desc())
        .limit(limit)
    )
    return [
        {
            "renewal_id": renewal.renewal_id,
            "policy_id": renewal.policy_id,
            "policy_number": policy.policy_number,
            "renewal_cycle": renewal.renewal_cycle,
            "renewal_status": renewal.renewal_status,
            "workflow_id": renewal.workflow_id,
            "response_deadline": renewal.response_deadline,
            "updated_at": renewal.updated_at,
        }
        for renewal, policy in (await session.execute(query)).all()
    ]


@router.get("/admin/renewal-metrics", dependencies=[Depends(require_roles("ADMIN"))])
async def renewal_metrics(session: SessionDep):
    total = await session.scalar(select(func.count()).select_from(Renewal)) or 0
    renewed = (
        await session.scalar(
            select(func.count()).select_from(Renewal).where(Renewal.renewal_status == "RENEWED")
        )
        or 0
    )
    pending = (
        await session.scalar(
            select(func.count())
            .select_from(Renewal)
            .where(Renewal.renewal_status.in_(["PENDING", "OFFERED", "ACCEPTED"]))
        )
        or 0
    )
    open_tasks = (
        await session.scalar(
            select(func.count())
            .select_from(AgentTask)
            .where(AgentTask.task_status.in_(["OPEN", "IN_PROGRESS", "ESCALATED"]))
        )
        or 0
    )
    payment_issues = (
        await session.scalar(
            select(func.count())
            .select_from(Payment)
            .where(Payment.payment_status.in_(["DECLINED", "UNKNOWN", "FAILED"]))
        )
        or 0
    )
    return {
        "total_renewals": total,
        "renewed": renewed,
        "pending": pending,
        "open_agent_tasks": open_tasks,
        "payment_issues": payment_issues,
        "conversion_rate": round(renewed / total, 4) if total else 0,
        "as_of": date.today().isoformat(),
    }
