from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.security import (
    decode_access_token,
    hash_password,
    issue_access_token,
    verify_password,
)
from app.db.session import get_session
from app.models import Customer, Policy, Renewal, User

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
SessionDep = Annotated[AsyncSession, Depends(get_session)]
bearer = HTTPBearer(auto_error=False)
Role = Literal["ADMIN", "AGENT", "CUSTOMER"]


class LoginRequest(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    password: str = Field(min_length=1, max_length=200)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()


class UserCreate(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    password: str = Field(min_length=12, max_length=200)
    role: Role
    customer_id: str | None = None

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("customer_id")
    @classmethod
    def customer_role_requires_link(cls, value, info):
        if info.data.get("role") == "CUSTOMER" and not value:
            raise ValueError("Customer users must be linked to a customer record")
        if info.data.get("role") != "CUSTOMER" and value:
            raise ValueError("Only customer users can be linked to a customer record")
        return value


async def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    session: SessionDep,
) -> User | None:
    if credentials is None:
        if settings.auth_required:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        return None
    try:
        claims = decode_access_token(credentials.credentials)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    user = await session.get(User, claims.get("sub"))
    if user is None or not user.is_active:
        raise HTTPException(status_code=401, detail="User is inactive or no longer exists")
    return user


def require_roles(*roles: str):
    async def check_role(user: Annotated[User | None, Depends(get_current_user)]):
        if not settings.auth_required:
            return user
        if user is None:
            raise HTTPException(status_code=401, detail="Authentication required")
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="Insufficient role for this operation")
        return user

    return check_role


async def assert_renewal_access(renewal_id: str, user: User | None, session: AsyncSession) -> None:
    if not settings.auth_required or user is None or user.role != "CUSTOMER":
        return
    customer_id = await session.scalar(
        select(Policy.customer_id)
        .join(Renewal, Renewal.policy_id == Policy.policy_id)
        .where(Renewal.renewal_id == renewal_id)
    )
    if customer_id != user.customer_id:
        raise HTTPException(status_code=403, detail="Renewal does not belong to this customer")


@router.post("/login")
async def login(payload: LoginRequest, session: SessionDep):
    user = await session.scalar(select(User).where(User.email == payload.email.lower()))
    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token, expires_in = issue_access_token(user.user_id, user.role, user.customer_id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "expires_in": expires_in,
        "user": {
            "user_id": user.user_id,
            "email": user.email,
            "role": user.role,
            "customer_id": user.customer_id,
        },
    }


@router.get("/me")
async def me(user: Annotated[User | None, Depends(get_current_user)]):
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return {
        "user_id": user.user_id,
        "email": user.email,
        "role": user.role,
        "customer_id": user.customer_id,
    }


@router.post("/users", status_code=201, dependencies=[Depends(require_roles("ADMIN"))])
async def create_user(payload: UserCreate, session: SessionDep):
    if await session.scalar(select(User.user_id).where(User.email == payload.email.lower())):
        raise HTTPException(status_code=409, detail="Email is already registered")
    if payload.customer_id and await session.get(Customer, payload.customer_id) is None:
        raise HTTPException(status_code=404, detail="Customer record not found")
    try:
        password_hash = hash_password(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    user = User(
        email=payload.email.lower(),
        password_hash=password_hash,
        role=payload.role,
        customer_id=payload.customer_id,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return {"user_id": user.user_id, "email": user.email, "role": user.role}
