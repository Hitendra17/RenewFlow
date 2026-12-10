from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Customer, Policy


class CustomerRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, customer_id: str) -> Customer | None:
        return await self.session.get(Customer, customer_id)

    async def by_email(self, email: str) -> Customer | None:
        return await self.session.scalar(select(Customer).where(Customer.email == email))

    async def list(self, offset: int, limit: int) -> list[Customer]:
        result = await self.session.scalars(
            select(Customer)
            .order_by(Customer.last_name, Customer.first_name)
            .offset(offset)
            .limit(limit)
        )
        return list(result.all())

    async def has_policies(self, customer_id: str) -> bool:
        return bool(
            await self.session.scalar(
                select(Policy.policy_id).where(Policy.customer_id == customer_id).limit(1)
            )
        )
