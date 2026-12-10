import json
from typing import Any

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Customer, Policy
from app.repositories.customers import CustomerRepository
from app.repositories.policies import PolicyRepository


def _audit(
    session: AsyncSession, action: str, entity_type: str, entity_id: str, data: dict[str, Any]
) -> None:
    session.add(
        AuditLog(
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            metadata_json=json.dumps(data, default=str),
        )
    )


async def _commit_or_conflict(session: AsyncSession, detail: str) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail=detail) from exc


class CustomerService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = CustomerRepository(session)

    async def create(self, data: dict[str, Any]) -> Customer:
        data = {
            **data,
            "email": str(data["email"]).lower(),
            "communication_preferences": ",".join(data["communication_preferences"]),
        }
        if await self.repo.by_email(data["email"]):
            raise HTTPException(status_code=409, detail="A customer with this email already exists")
        customer = Customer(**data)
        self.session.add(customer)
        await self.session.flush()
        _audit(
            self.session,
            "CUSTOMER_CREATED",
            "Customer",
            customer.customer_id,
            {"email": customer.email},
        )
        await _commit_or_conflict(self.session, "Customer email already exists")
        await self.session.refresh(customer)
        return customer

    async def get(self, customer_id: str) -> Customer:
        customer = await self.repo.get(customer_id)
        if customer is None:
            raise HTTPException(status_code=404, detail="Customer not found")
        return customer

    async def list(self, offset: int, limit: int) -> list[Customer]:
        return await self.repo.list(offset, limit)

    async def update(self, customer_id: str, data: dict[str, Any]) -> Customer:
        customer = await self.get(customer_id)
        changes = {key: value for key, value in data.items() if value is not None}
        if not changes:
            raise HTTPException(status_code=422, detail="At least one update field is required")
        if "email" in changes:
            changes["email"] = str(changes["email"]).lower()
            existing = await self.repo.by_email(changes["email"])
            if existing and existing.customer_id != customer_id:
                raise HTTPException(
                    status_code=409, detail="A customer with this email already exists"
                )
        if "communication_preferences" in changes:
            changes["communication_preferences"] = ",".join(changes["communication_preferences"])
        for key, value in changes.items():
            setattr(customer, key, value)
        _audit(self.session, "CUSTOMER_UPDATED", "Customer", customer_id, changes)
        await _commit_or_conflict(self.session, "Customer update conflicts with existing data")
        await self.session.refresh(customer)
        return customer

    async def delete(self, customer_id: str) -> None:
        customer = await self.get(customer_id)
        if await self.repo.has_policies(customer_id):
            raise HTTPException(
                status_code=409, detail="Customer has policies and cannot be deleted"
            )
        _audit(self.session, "CUSTOMER_DELETED", "Customer", customer_id, {"email": customer.email})
        await self.session.delete(customer)
        await _commit_or_conflict(
            self.session, "Customer has dependent records and cannot be deleted"
        )


class PolicyService:
    def __init__(self, session: AsyncSession):
        self.session = session
        self.repo = PolicyRepository(session)
        self.customers = CustomerRepository(session)

    async def create(self, data: dict[str, Any]) -> Policy:
        if await self.customers.get(data["customer_id"]) is None:
            raise HTTPException(status_code=404, detail="Customer not found")
        data = {
            **data,
            "policy_type": str(data["policy_type"]),
            "policy_status": str(data["policy_status"]),
        }
        if await self.repo.by_number(data["policy_number"]):
            raise HTTPException(status_code=409, detail="Policy number already exists")
        policy = Policy(**data)
        self.session.add(policy)
        await self.session.flush()
        _audit(
            self.session,
            "POLICY_CREATED",
            "Policy",
            policy.policy_id,
            {"policy_number": policy.policy_number},
        )
        await _commit_or_conflict(self.session, "Policy number already exists")
        await self.session.refresh(policy)
        return policy

    async def get(self, policy_id: str) -> Policy:
        policy = await self.repo.get(policy_id)
        if policy is None:
            raise HTTPException(status_code=404, detail="Policy not found")
        return policy

    async def list(
        self, offset: int, limit: int, status: str | None, customer_id: str | None
    ) -> list[Policy]:
        if customer_id and await self.customers.get(customer_id) is None:
            raise HTTPException(status_code=404, detail="Customer not found")
        return await self.repo.list(offset, limit, status, customer_id)

    async def update(self, policy_id: str, data: dict[str, Any]) -> Policy:
        policy = await self.get(policy_id)
        changes = {key: value for key, value in data.items() if value is not None}
        if not changes:
            raise HTTPException(status_code=422, detail="At least one update field is required")
        start = changes.get("start_date", policy.start_date)
        expiry = changes.get("expiry_date", policy.expiry_date)
        if expiry <= start:
            raise HTTPException(status_code=422, detail="expiry_date must be after start_date")
        for field in ("policy_type", "policy_status"):
            if field in changes:
                changes[field] = str(changes[field])
        for key, value in changes.items():
            setattr(policy, key, value)
        _audit(self.session, "POLICY_UPDATED", "Policy", policy_id, changes)
        await _commit_or_conflict(self.session, "Policy update conflicts with existing data")
        await self.session.refresh(policy)
        return policy

    async def delete(self, policy_id: str) -> None:
        policy = await self.get(policy_id)
        if await self.repo.has_renewals(policy_id):
            raise HTTPException(
                status_code=409, detail="Policy has renewal history and cannot be deleted"
            )
        _audit(
            self.session,
            "POLICY_DELETED",
            "Policy",
            policy_id,
            {"policy_number": policy.policy_number},
        )
        await self.session.delete(policy)
        await _commit_or_conflict(
            self.session, "Policy has dependent records and cannot be deleted"
        )
