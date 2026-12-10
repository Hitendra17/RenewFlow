from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth_routes import assert_renewal_access, get_current_user, require_roles
from app.db.session import get_session
from app.models import Renewal, RenewalNotice, User
from app.schemas.notification import NotificationRead

router = APIRouter(prefix="/api/v1/renewals")
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.get(
    "/{renewal_id}/notices",
    response_model=list[NotificationRead],
    dependencies=[Depends(require_roles("ADMIN", "AGENT", "CUSTOMER"))],
)
async def notification_history(
    renewal_id: str,
    session: SessionDep,
    user: Annotated[User | None, Depends(get_current_user)],
):
    if await session.get(Renewal, renewal_id) is None:
        raise HTTPException(status_code=404, detail="Renewal not found")
    await assert_renewal_access(renewal_id, user, session)
    result = await session.scalars(
        select(RenewalNotice)
        .where(RenewalNotice.renewal_id == renewal_id)
        .order_by(RenewalNotice.sent_at, RenewalNotice.notice_id)
    )
    return list(result.all())
