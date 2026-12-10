"""Provider boundary for email/SMS delivery; providers never access the business database."""

import asyncio
import hashlib
import logging
import os
from dataclasses import dataclass
from typing import Protocol

from app.core.config import settings

logger = logging.getLogger("renewflow.notifications")


@dataclass(frozen=True)
class NotificationMessage:
    destination: str
    subject: str
    body: str
    idempotency_key: str


@dataclass(frozen=True)
class DeliveryReceipt:
    provider_reference: str
    status: str = "SENT"


class NotificationProvider(Protocol):
    async def send(self, message: NotificationMessage) -> DeliveryReceipt: ...


class MockProvider:
    """Local provider that records delivery in process memory and supports deterministic failures."""

    def __init__(self, channel: str):
        self.channel = channel
        self.sent: dict[str, DeliveryReceipt] = {}
        self.failures_remaining = int(os.getenv(f"MOCK_{channel.upper()}_FAILURES", "0"))

    async def send(self, message: NotificationMessage) -> DeliveryReceipt:
        if message.idempotency_key in self.sent:
            return self.sent[message.idempotency_key]
        if self.failures_remaining > 0:
            self.failures_remaining -= 1
            raise RuntimeError(f"Injected local {self.channel} provider failure")
        digest = hashlib.sha256(message.idempotency_key.encode()).hexdigest()[:16]
        receipt = DeliveryReceipt(provider_reference=f"mock-{self.channel}-{digest}")
        self.sent[message.idempotency_key] = receipt
        logger.info(
            "Mock %s notification delivered to %s", self.channel, _mask(message.destination)
        )
        return receipt


class AzureEmailProvider:
    async def send(self, message: NotificationMessage) -> DeliveryReceipt:
        return await asyncio.to_thread(self._send_sync, message)

    @staticmethod
    def _send_sync(message: NotificationMessage) -> DeliveryReceipt:
        from azure.communication.email import EmailClient

        connection = settings.acs_connection_string
        if not connection or not settings.acs_email_sender:
            raise RuntimeError(
                "ACS_CONNECTION_STRING and ACS_EMAIL_SENDER are required for Azure email"
            )
        client = EmailClient.from_connection_string(connection)
        response = client.begin_send(
            {
                "senderAddress": settings.acs_email_sender,
                "recipients": {"to": [{"address": message.destination}]},
                "content": {"subject": message.subject, "plainText": message.body},
            }
        ).result()
        if response.get("status") != "Succeeded":
            raise RuntimeError(f"Azure Communication Services email did not succeed: {response}")
        return DeliveryReceipt(provider_reference=str(response.get("id", "acs-email")))


class AzureSmsProvider:
    async def send(self, message: NotificationMessage) -> DeliveryReceipt:
        return await asyncio.to_thread(self._send_sync, message)

    @staticmethod
    def _send_sync(message: NotificationMessage) -> DeliveryReceipt:
        from azure.communication.sms import SmsClient

        connection = settings.acs_connection_string
        if not connection or not settings.acs_sms_from:
            raise RuntimeError("ACS_CONNECTION_STRING and ACS_SMS_FROM are required for Azure SMS")
        client = SmsClient.from_connection_string(connection)
        responses = client.send(
            settings.acs_sms_from, message.destination, message.body, tag=message.idempotency_key
        )
        result = responses[0]
        if not result.successful:
            raise RuntimeError(f"Azure Communication Services SMS failed: {result}")
        return DeliveryReceipt(provider_reference=str(result.message_id))


def _mask(destination: str) -> str:
    if "@" in destination:
        local, domain = destination.split("@", 1)
        return f"{local[:1]}***@{domain}"
    return f"***{destination[-4:]}"


def get_provider(channel: str) -> NotificationProvider:
    provider = settings.notification_provider.lower()
    if provider == "mock":
        return _mock_providers.setdefault(channel, MockProvider(channel))
    if provider == "azure" and channel == "email":
        return AzureEmailProvider()
    if provider == "azure" and channel == "sms":
        return AzureSmsProvider()
    raise ValueError(f"Unsupported notification provider/channel combination: {provider}/{channel}")


_mock_providers: dict[str, MockProvider] = {}
