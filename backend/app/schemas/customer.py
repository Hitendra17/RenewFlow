from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class CustomerCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    phone: str | None = Field(default=None, max_length=30)
    communication_preferences: list[str] = Field(default_factory=lambda: ["email"], min_length=1)

    @field_validator("communication_preferences")
    @classmethod
    def validate_channels(cls, channels: list[str]) -> list[str]:
        normalized = sorted({channel.lower() for channel in channels})
        allowed = {"email", "sms", "phone", "postal"}
        if not set(normalized) <= allowed:
            raise ValueError("communication_preferences must use email, sms, phone, or postal")
        return normalized


class CustomerUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    email: str | None = Field(
        default=None, min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$"
    )
    phone: str | None = Field(default=None, max_length=30)
    communication_preferences: list[str] | None = None

    @field_validator("communication_preferences")
    @classmethod
    def validate_channels(cls, channels: list[str] | None) -> list[str] | None:
        if channels is None:
            return channels
        normalized = sorted({channel.lower() for channel in channels})
        if not normalized or not set(normalized) <= {"email", "sms", "phone", "postal"}:
            raise ValueError("provide one or more supported communication preferences")
        return normalized


class CustomerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    customer_id: str
    first_name: str
    last_name: str
    email: str = Field(min_length=3, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    phone: str | None
    communication_preferences: list[str]
    created_at: datetime

    @field_validator("communication_preferences", mode="before")
    @classmethod
    def split_preferences(cls, value: str | list[str]) -> list[str]:
        return value.split(",") if isinstance(value, str) else value
