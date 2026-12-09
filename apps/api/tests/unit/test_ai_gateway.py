import asyncio
from decimal import Decimal
from uuid import uuid4

import pytest

from synapsex.modules.ai.accounting import BudgetedGateway, Reservation
from synapsex.modules.ai.gateway import (
    Gateway,
    Generation,
    Model,
    ModelPrice,
    ModelUnavailable,
    ProviderOutcomeUnknown,
    ProviderRejected,
    ProviderResult,
    Usage,
)

PRICE = ModelPrice("test-v1", "USD", Decimal("1.50"), Decimal("3"))
MODELS = {
    name: Model(name, name, f"exact-{name}", "test", 100, 25, PRICE) for name in ("first", "second")
}


class FakeProvider:
    def __init__(self, result: ProviderResult | None, *, slow: bool = False) -> None:
        self.result = result
        self.slow = slow
        self.calls: list[str] = []

    async def generate(self, model: str, prompt: str, max_output_tokens: int) -> ProviderResult:
        self.calls.append(model)
        if self.slow:
            await asyncio.sleep(10)
        if self.result is None:
            raise ProviderRejected
        return self.result


class Ledger:
    def __init__(self) -> None:
        self.events: list[tuple[str, Decimal | None]] = []

    async def reserve(self, reservation: Reservation) -> None:
        self.events.append(("reserve", reservation.amount))

    async def release(self, reservation: Reservation) -> None:
        self.events.append(("release", reservation.amount))

    async def reconcile(self, reservation: Reservation, result: Generation) -> None:
        self.events.append(("reconcile", result.cost))


def test_pinned_model_never_falls_back_and_auto_uses_policy() -> None:
    first = FakeProvider(None)
    second = FakeProvider(ProviderResult("answer", Usage(10, 5)))
    gateway = Gateway(
        MODELS,
        {"first": first, "second": second},
        auto_order=("first", "second"),
        retry_delay_seconds=0,
    )
    with pytest.raises(ModelUnavailable):
        gateway.candidates("second", 95, 10)
    with pytest.raises(ProviderRejected):
        asyncio.run(gateway.generate("first", "prompt", input_tokens=10, max_output_tokens=10))
    assert first.calls == ["exact-first", "exact-first"] and second.calls == []
    result = asyncio.run(gateway.generate("auto", "prompt", input_tokens=10, max_output_tokens=10))
    assert second.calls == ["exact-second"]
    assert result.model.price.version == "test-v1"
    assert result.cost == Decimal("0.000030")


def test_budget_remains_pending_when_usage_or_provider_outcome_is_unknown() -> None:
    ledger = Ledger()
    provider = FakeProvider(ProviderResult("answer", None))
    gateway = BudgetedGateway(Gateway(MODELS, {"first": provider}, timeout_seconds=0.1), ledger)
    args = (uuid4(), uuid4(), "first", "prompt")
    asyncio.run(gateway.generate(*args, input_tokens=10, max_output_tokens=10))
    assert ledger.events == [("reserve", Decimal("0.000045")), ("reconcile", None)]
    provider.slow = True
    with pytest.raises(ProviderOutcomeUnknown):
        asyncio.run(gateway.generate(*args, input_tokens=10, max_output_tokens=10))
    assert ledger.events[-1] == ("reserve", Decimal("0.000045"))
    assert provider.calls == ["exact-first", "exact-first"]
