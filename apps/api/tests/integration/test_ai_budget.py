import asyncio
import os
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, delete, insert, select

from synapsex.identity.schema import workspaces
from synapsex.modules.ai.accounting import Reservation
from synapsex.modules.ai.gateway import Generation, Model, ModelPrice, Usage
from synapsex.modules.ai.ledger import BudgetExceeded, PostgresBudgetLedger, budgets, reservations


def test_concurrent_ai_reservation_and_usage_reconciliation() -> None:
    owner_url = os.getenv("SYNAPSEX_TEST_MIGRATION_DATABASE_URL")
    runtime_url = os.getenv("SYNAPSEX_TEST_DATABASE_URL")
    if not owner_url or not runtime_url:
        pytest.skip("Set connection URLs for an isolated, migrated test PostgreSQL")
    owner = create_engine(owner_url, hide_parameters=True)
    runtime = create_engine(runtime_url, hide_parameters=True)
    scope = uuid4()
    price = ModelPrice("test-v1", "USD", Decimal("2"), Decimal("3"))
    model = Model("synthetic", "fixture", "model", "test", 100, 25, price)
    ledger = PostgresBudgetLedger(runtime)
    with owner.begin() as db:
        db.execute(insert(workspaces).values(id=scope, name="Synthetic AI"))
        db.execute(insert(budgets).values(workspace_id=scope, currency="USD", amount=10))

    async def verify() -> None:
        first, second = [Reservation(scope, uuid4(), "USD", Decimal(7)) for _ in range(2)]
        outcomes = await asyncio.gather(
            ledger.reserve(first), ledger.reserve(second), return_exceptions=True
        )
        assert sum(isinstance(outcome, BudgetExceeded) for outcome in outcomes) == 1
        winner = first if outcomes[0] is None else second
        usage = Usage(1, 1)
        await ledger.reconcile(winner, Generation(model, "synthetic", usage, price.cost(usage)))
        next_run = Reservation(scope, uuid4(), "USD", Decimal(9))
        await ledger.reserve(next_run)
        await ledger.reconcile(next_run, Generation(model, "synthetic", None, None))
        with pytest.raises(BudgetExceeded):
            await ledger.reserve(Reservation(scope, uuid4(), "USD", Decimal(2)))

    try:
        asyncio.run(verify())
        with owner.connect() as db:
            rows = (
                db.execute(select(reservations).where(reservations.c.workspace_id == scope))
                .mappings()
                .all()
            )
        assert {row.status for row in rows} == {"settled", "pending"}
        assert {row.actual for row in rows} == {Decimal("0.000005"), None}
        assert {row.price_version for row in rows} == {"test-v1"}
        assert {(row.input_tokens, row.output_tokens) for row in rows} == {(1, 1), (None, None)}
    finally:
        with owner.begin() as db:
            db.execute(delete(reservations).where(reservations.c.workspace_id == scope))
            db.execute(delete(budgets).where(budgets.c.workspace_id == scope))
            db.execute(delete(workspaces).where(workspaces.c.id == scope))
        runtime.dispose()
        owner.dispose()
