from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class PaymentRequest(BaseModel):
    renewal_id: str = Field(min_length=36, max_length=36)


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    payment_id: str
    renewal_id: str
    amount: Decimal
    payment_status: str
    verification_attempts: int
    verified_at: datetime | None
    last_error: str | None
    gateway_reference: str | None
    idempotency_key: str
    created_at: datetime
    updated_at: datetime
