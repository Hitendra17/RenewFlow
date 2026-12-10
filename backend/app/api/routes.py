from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth_routes import assert_renewal_access, get_current_user, require_roles
from app.db.session import get_session
from app.models import Policy, Renewal, User
from app.schemas.renewal import RenewalRead

router = APIRouter(prefix="/api/v1")


@router.get(
    "/renewals",
    response_model=list[RenewalRead],
    dependencies=[Depends(require_roles("ADMIN", "AGENT"))],
)
async def list_renewals(status: str | None = None, session: AsyncSession = Depends(get_session)):
    query = select(Renewal).order_by(Renewal.response_deadline)
    if status:
        query = query.where(Renewal.renewal_status == status.upper())
    return list((await session.scalars(query)).all())


@router.get(
    "/renewals/{renewal_id}",
    response_model=RenewalRead,
    dependencies=[Depends(require_roles("ADMIN", "AGENT", "CUSTOMER"))],
)
async def get_renewal(
    renewal_id: str,
    session: AsyncSession = Depends(get_session),
    user: User | None = Depends(get_current_user),
):
    renewal = await session.get(Renewal, renewal_id)
    if not renewal:
        raise HTTPException(status_code=404, detail="Renewal not found")
    await assert_renewal_access(renewal_id, user, session)
    return renewal


@router.get("/admin/dashboard", dependencies=[Depends(require_roles("ADMIN"))])
async def dashboard(session: AsyncSession = Depends(get_session)):
    policies = await session.scalar(select(func.count()).select_from(Policy)) or 0
    renewals = await session.scalar(select(func.count()).select_from(Renewal)) or 0
    pending = (
        await session.scalar(
            select(func.count()).select_from(Renewal).where(Renewal.renewal_status == "PENDING")
        )
        or 0
    )
    expiring = (
        await session.scalar(
            select(func.count())
            .select_from(Policy)
            .where(Policy.policy_status == "ACTIVE", Policy.expiry_date >= date.today())
        )
        or 0
    )
    return {
        "total_policies": policies,
        "total_renewals": renewals,
        "pending_renewals": pending,
        "active_policies_with_expiry": expiring,
    }
