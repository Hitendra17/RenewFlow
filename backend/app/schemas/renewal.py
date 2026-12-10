from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class PolicyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    policy_id: str
    policy_number: str
    customer_id: str
    policy_type: str
    coverage_amount: Decimal
    premium_amount: Decimal
    start_date: date
    expiry_date: date
    policy_status: str
    auto_renew_enabled: bool


class RenewalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    renewal_id: str
    policy_id: str
    renewal_cycle: int
    renewal_status: str
    proposed_premium: Decimal
    renewal_start_date: date
    response_deadline: date
    workflow_id: str | None
