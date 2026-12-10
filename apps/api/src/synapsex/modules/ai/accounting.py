from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol
from uuid import UUID

from .gateway import Gateway, Generation, ModelUnavailable, ProviderRejected, Usage


@dataclass(frozen=True)
class Reservation:
    workspace_id: UUID
    run_id: UUID
    currency: str
    amount: Decimal


class BudgetLedger(Protocol):
    async def reserve(self, reservation: Reservation) -> None:
        """Atomically verify the available AI budget and reserve funds for a new run."""
        ...

    async def release(self, reservation: Reservation) -> None:
        """Release funds after a confirmed rejection without processing."""
        ...

    async def reconcile(self, reservation: Reservation, result: Generation) -> None:
        """Record actual cost or leave a pending reservation when usage is absent."""
        ...


class BudgetedGateway:
    def __init__(self, gateway: Gateway, ledger: BudgetLedger) -> None:
        self.gateway = gateway
        self.ledger = ledger

    async def generate(
        self,
        workspace_id: UUID,
        run_id: UUID,
        selection: str,
        prompt: str,
        *,
        input_tokens: int,
        max_output_tokens: int,
        reserve_full_context: bool = False,
    ) -> Generation:
        candidates = self.gateway.candidates(selection, input_tokens, max_output_tokens)
        currency = candidates[0].price.currency
        if any(model.price.currency != currency for model in candidates):
            raise ModelUnavailable
        reservation = Reservation(
            workspace_id,
            run_id,
            currency,
            max(
                model.price.cost(
                    Usage(
                        model.context_tokens if reserve_full_context else input_tokens,
                        max_output_tokens,
                    )
                )
                for model in candidates
            ),
        )
        await self.ledger.reserve(reservation)
        try:
            result = await self.gateway.generate(
                selection, prompt, input_tokens=input_tokens, max_output_tokens=max_output_tokens
            )
        except ProviderRejected:
            await self.ledger.release(reservation)
            raise
        # A timeout, cancellation, or failed reconciliation leaves the prior reservation
        # intact. Releasing it would conceal a possible provider charge.
        await self.ledger.reconcile(reservation, result)
        return result
