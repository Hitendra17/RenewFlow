from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth_routes import require_roles
from app.db.session import get_session
from app.schemas.customer import CustomerCreate, CustomerRead, CustomerUpdate
from app.schemas.policy import PolicyCreate, PolicyRead, PolicyStatus, PolicyUpdate
from app.services.domain import CustomerService, PolicyService

router = APIRouter(prefix="/api/v1", dependencies=[Depends(require_roles("ADMIN"))])
SessionDep = Annotated[AsyncSession, Depends(get_session)]


@router.post("/customers", response_model=CustomerRead, status_code=status.HTTP_201_CREATED)
async def create_customer(payload: CustomerCreate, session: SessionDep):
    return await CustomerService(session).create(payload.model_dump())


@router.get("/customers", response_model=list[CustomerRead])
async def list_customers(
    session: SessionDep, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)
):
    return await CustomerService(session).list(offset, limit)


@router.get("/customers/{customer_id}", response_model=CustomerRead)
async def get_customer(customer_id: str, session: SessionDep):
    return await CustomerService(session).get(customer_id)


@router.patch("/customers/{customer_id}", response_model=CustomerRead)
@router.put("/customers/{customer_id}", response_model=CustomerRead)
async def update_customer(customer_id: str, payload: CustomerUpdate, session: SessionDep):
    return await CustomerService(session).update(
        customer_id, payload.model_dump(exclude_unset=True)
    )


@router.delete("/customers/{customer_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_customer(customer_id: str, session: SessionDep):
    await CustomerService(session).delete(customer_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/policies", response_model=PolicyRead, status_code=status.HTTP_201_CREATED)
async def create_policy(payload: PolicyCreate, session: SessionDep):
    return await PolicyService(session).create(payload.model_dump())


@router.get("/policies", response_model=list[PolicyRead])
async def list_policies(
    session: SessionDep,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    policy_status: PolicyStatus | None = Query(default=None, alias="status"),
    customer_id: str | None = None,
):
    return await PolicyService(session).list(
        offset, limit, policy_status.value if policy_status else None, customer_id
    )


@router.get("/policies/{policy_id}", response_model=PolicyRead)
async def get_policy(policy_id: str, session: SessionDep):
    return await PolicyService(session).get(policy_id)


@router.patch("/policies/{policy_id}", response_model=PolicyRead)
@router.put("/policies/{policy_id}", response_model=PolicyRead)
async def update_policy(policy_id: str, payload: PolicyUpdate, session: SessionDep):
    return await PolicyService(session).update(policy_id, payload.model_dump(exclude_unset=True))


@router.delete("/policies/{policy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_policy(policy_id: str, session: SessionDep):
    await PolicyService(session).delete(policy_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
