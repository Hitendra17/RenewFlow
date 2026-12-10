from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class RecommendationScoreRequest(BaseModel):
    policy_id: str = Field(min_length=1, max_length=36)
    renewal_id: str | None = Field(default=None, min_length=1, max_length=36)


class RecommendationReviewRequest(BaseModel):
    decision: Literal["APPROVE", "REJECT", "MODIFY"]
    note: str | None = Field(default=None, max_length=2000)
    modified_premium: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
