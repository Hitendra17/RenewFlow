from datetime import datetime

from pydantic import BaseModel, ConfigDict


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    notice_id: str
    renewal_id: str
    notification_type: str
    channel: str
    delivery_status: str
    attempt_count: int
    last_error: str | None
    sent_at: datetime | None
    provider_reference: str | None
