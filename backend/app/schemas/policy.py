from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PolicyType(StrEnum):
    HEALTH = "HEALTH"
    MOTOR = "MOTOR"
    LIFE = "LIFE"
    HOME = "HOME"
    TRAVEL = "TRAVEL"


class PolicyStatus(StrEnum):
    ACTIVE = "ACTIVE"
    CANCELLED = "CANCELLED"
    EXPIRED = "EXPIRED"
    UNDER_REVIEW = "UNDER_REVIEW"


class PolicyCreate(BaseModel):
    policy_number: str = Field(min_length=4, max_length=40, pattern=r"^[A-Za-z0-9-]+$")
    customer_id: str = Field(min_length=36, max_length=36)
    policy_type: PolicyType
    coverage_amount: Decimal = Field(gt=0, max_digits=14, decimal_places=2)
    premium_amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    start_date: date
    expiry_date: date
    policy_status: PolicyStatus = PolicyStatus.ACTIVE
    auto_renew_enabled: bool = False

    @model_validator(mode="after")
    def validate_dates(self):
        if self.expiry_date <= self.start_date:
            raise ValueError("expiry_date must be after start_date")
        return self


class PolicyUpdate(BaseModel):
    policy_type: PolicyType | None = None
    coverage_amount: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=2)
    premium_amount: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    start_date: date | None = None
    expiry_date: date | None = None
    policy_status: PolicyStatus | None = None
    auto_renew_enabled: bool | None = None

    @model_validator(mode="after")
    def validate_dates(self):
        if self.start_date and self.expiry_date and self.expiry_date <= self.start_date:
            raise ValueError("expiry_date must be after start_date")
        return self


class PolicyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    policy_id: str
    policy_number: str
    customer_id: str
    policy_type: PolicyType
    coverage_amount: Decimal
    premium_amount: Decimal
    start_date: date
    expiry_date: date
    policy_status: PolicyStatus
    auto_renew_enabled: bool
    created_at: datetime
    updated_at: datetime
