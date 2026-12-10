"""Payment gateway contract and deterministic local mock; card data never enters this layer."""

import asyncio
import hashlib
import os
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import Protocol


class GatewayStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    DECLINED = "DECLINED"
    PENDING = "PENDING"
    UNKNOWN = "UNKNOWN"


class GatewayTimeoutError(TimeoutError):
    """Provider response was lost; the charge may still have succeeded."""


@dataclass(frozen=True)
class GatewayResult:
    status: GatewayStatus
    reference: str | None


class PaymentGateway(Protocol):
    async def initiate(self, amount: Decimal, idempotency_key: str) -> GatewayResult: ...
    async def verify(self, idempotency_key: str) -> GatewayResult: ...


class MockPaymentGateway:
    """In-memory gateway simulator with idempotent references and failure scenarios."""

    def __init__(self, scenario: str | None = None):
        self.scenario = (scenario or os.getenv("MOCK_PAYMENT_SCENARIO", "success")).lower()
        self.transactions: dict[str, GatewayResult] = {}
        self.verification_count: dict[str, int] = {}
        self._timeout_raised: set[str] = set()

    async def initiate(self, amount: Decimal, idempotency_key: str) -> GatewayResult:
        existing = self.transactions.get(idempotency_key)
        if existing:
            if (
                self.scenario == "timeout_after_success"
                and idempotency_key not in self._timeout_raised
            ):
                self._timeout_raised.add(idempotency_key)
                raise GatewayTimeoutError("Gateway response timed out after acceptance")
            return existing
        digest = hashlib.sha256(idempotency_key.encode()).hexdigest()[:20]
        reference = f"mock-pay-{digest}"
        if self.scenario == "decline":
            result = GatewayResult(GatewayStatus.DECLINED, reference)
        elif self.scenario in {"pending", "pending_then_success", "timeout_unknown"}:
            result = GatewayResult(
                GatewayStatus.PENDING
                if self.scenario != "timeout_unknown"
                else GatewayStatus.UNKNOWN,
                reference if self.scenario != "timeout_unknown" else None,
            )
        else:
            result = GatewayResult(GatewayStatus.SUCCEEDED, reference)
        self.transactions[idempotency_key] = result
        if self.scenario == "timeout_after_success" and idempotency_key not in self._timeout_raised:
            self._timeout_raised.add(idempotency_key)
            raise GatewayTimeoutError("Gateway response timed out after acceptance")
        return result

    async def verify(self, idempotency_key: str) -> GatewayResult:
        self.verification_count[idempotency_key] = (
            self.verification_count.get(idempotency_key, 0) + 1
        )
        result = self.transactions.get(idempotency_key)
        if result is None:
            return GatewayResult(GatewayStatus.UNKNOWN, None)
        if (
            self.scenario == "pending_then_success"
            and result.status == GatewayStatus.PENDING
            and self.verification_count[idempotency_key] >= 2
        ):
            result = GatewayResult(GatewayStatus.SUCCEEDED, result.reference)
            self.transactions[idempotency_key] = result
        return result


class MockPaymentGatewayAdapter:
    def __init__(self):
        self.gateway = MockPaymentGateway()

    async def initiate(self, amount: Decimal, idempotency_key: str) -> GatewayResult:
        return await self.gateway.initiate(amount, idempotency_key)

    async def verify(self, idempotency_key: str) -> GatewayResult:
        await asyncio.sleep(0)
        return await self.gateway.verify(idempotency_key)


_gateway: PaymentGateway | None = None


def get_payment_gateway() -> PaymentGateway:
    global _gateway
    if _gateway is None:
        _gateway = MockPaymentGatewayAdapter()
    return _gateway


def reset_payment_gateway(gateway: PaymentGateway | None = None) -> None:
    """Replace the process-local gateway, primarily for isolated tests."""
    global _gateway
    _gateway = gateway
