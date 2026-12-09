"""Provider-independent model selection and generation policy."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class ModelPrice:
    version: str
    currency: str
    input_per_million: Decimal
    output_per_million: Decimal

    def __post_init__(self) -> None:
        if not self.version or re.fullmatch(r"[A-Z]{3}", self.currency) is None:
            raise ValueError("AI prices require a version and an ISO currency code")
        if any(
            not rate.is_finite() or rate < 0
            for rate in (
                self.input_per_million,
                self.output_per_million,
            )
        ):
            raise ValueError("AI prices must be finite and nonnegative")

    def cost(self, usage: Usage) -> Decimal:
        return (
            self.input_per_million * usage.input_tokens
            + self.output_per_million * usage.output_tokens
        ) / Decimal(1_000_000)


@dataclass(frozen=True)
class Model:
    id: str
    provider: str
    provider_model: str
    region: str
    context_tokens: int
    output_tokens: int
    price: ModelPrice


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class ProviderResult:
    text: str
    usage: Usage | None


@dataclass(frozen=True)
class Generation:
    model: Model
    text: str
    usage: Usage | None
    cost: Decimal | None


class ModelUnavailable(Exception):
    """The model is absent from the allowed registry or exceeds its limits."""


class ProviderRejected(Exception):
    """The provider confirms that it rejected the request before processing."""


class ProviderOutcomeUnknown(Exception):
    """Processing or billing could have occurred before the connection failed."""


class Provider(Protocol):
    async def generate(self, model: str, prompt: str, max_output_tokens: int) -> ProviderResult:
        """Return provider usage or None when usage is unavailable."""
        ...


class Gateway:
    def __init__(
        self,
        models: Mapping[str, Model],
        providers: Mapping[str, Provider],
        *,
        auto_order: Sequence[str] = (),
        timeout_seconds: float = 30,
        retry_delay_seconds: float = 0.25,
    ) -> None:
        self.models = dict(models)
        self.providers = dict(providers)
        self.auto_order = tuple(auto_order)
        self.timeout_seconds = timeout_seconds
        self.retry_delay_seconds = retry_delay_seconds

    def candidates(self, selection: str, input_tokens: int, output_tokens: int) -> list[Model]:
        keys = self.auto_order if selection == "auto" else (selection,)
        candidates = [
            model
            for key in keys
            if (model := self.models.get(key)) is not None
            and model.provider in self.providers
            and 0 < output_tokens <= model.output_tokens
            and 0 <= input_tokens <= model.context_tokens - output_tokens
        ]
        if not candidates:
            raise ModelUnavailable
        return candidates

    async def generate(
        self, selection: str, prompt: str, *, input_tokens: int, max_output_tokens: int
    ) -> Generation:
        candidates = self.candidates(selection, input_tokens, max_output_tokens)
        try:
            # One deadline covers retries and fallback. An ambiguous timeout never retries
            # because the provider might already have accepted and billed the request.
            async with asyncio.timeout(self.timeout_seconds):
                for model in candidates:
                    provider = self.providers[model.provider]
                    try:
                        result = await provider.generate(
                            model.provider_model, prompt, max_output_tokens
                        )
                    except ProviderRejected:
                        await asyncio.sleep(self.retry_delay_seconds)
                        try:
                            result = await provider.generate(
                                model.provider_model, prompt, max_output_tokens
                            )
                        except ProviderRejected:
                            continue
                    usage = result.usage
                    if usage is not None and (usage.input_tokens < 0 or usage.output_tokens < 0):
                        usage = None
                    cost = model.price.cost(usage) if usage is not None else None
                    return Generation(model=model, text=result.text, usage=usage, cost=cost)
        except TimeoutError as error:
            raise ProviderOutcomeUnknown from error
        raise ProviderRejected
