from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Policy, Renewal


class PolicyRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, policy_id: str) -> Policy | None:
        return await self.session.get(Policy, policy_id)

    async def by_number(self, policy_number: str) -> Policy | None:
        return await self.session.scalar(
            select(Policy).where(Policy.policy_number == policy_number)
        )

    async def has_renewals(self, policy_id: str) -> bool:
        return bool(
            await self.session.scalar(
                select(Renewal.renewal_id).where(Renewal.policy_id == policy_id).limit(1)
            )
        )

    async def list(
        self, offset: int, limit: int, status: str | None, customer_id: str | None
    ) -> list[Policy]:
        query = select(Policy).order_by(Policy.expiry_date).offset(offset).limit(limit)
        if status:
            query = query.where(Policy.policy_status == status)
        if customer_id:
            query = query.where(Policy.customer_id == customer_id)
        return list((await self.session.scalars(query)).all())
