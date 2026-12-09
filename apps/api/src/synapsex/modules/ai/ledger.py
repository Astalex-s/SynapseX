import asyncio

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Engine,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    Table,
    Text,
    Uuid,
    case,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert

from synapsex.identity.schema import metadata

from .accounting import Reservation
from .gateway import Generation

budgets = Table(
    "ai_budgets",
    metadata,
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
    Column("currency", Text, primary_key=True),
    Column("amount", Numeric(), nullable=False),
    CheckConstraint("amount >= 0 AND currency ~ '^[A-Z]{3}$'", name="ai_budget_valid"),
)
reservations = Table(
    "ai_reservations",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("run_id", Uuid, primary_key=True),
    Column("currency", Text, nullable=False),
    Column("reserved", Numeric(), nullable=False),
    Column("actual", Numeric()),
    Column("status", Text, nullable=False),
    Column("model_id", Text),
    Column("price_version", Text),
    Column("input_tokens", BigInteger),
    Column("output_tokens", BigInteger),
    ForeignKeyConstraint(
        ["workspace_id", "currency"],
        ["ai_budgets.workspace_id", "ai_budgets.currency"],
        name="fk_ai_reservation_budget",
    ),
    CheckConstraint("reserved >= 0 AND actual >= 0", name="ai_reservation_amounts"),
    CheckConstraint("status IN ('pending', 'settled', 'released')", name="ai_reservation_status"),
    Index("ix_ai_reservations_currency", "workspace_id", "currency"),
)
budget = budgets.c
run = reservations.c


class BudgetExceeded(Exception):
    pass


class RunAlreadyReserved(Exception):
    pass


class PostgresBudgetLedger:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    async def reserve(self, reservation: Reservation) -> None:
        await asyncio.to_thread(self._reserve, reservation)

    def _reserve(self, reservation: Reservation) -> None:
        # A transaction-scoped lock serializes budget reads and reservations in a currency.
        with self.engine.begin() as db:
            db.execute(
                select(
                    func.pg_advisory_xact_lock(
                        func.hashtextextended(
                            f"synapsex:ai-budget:{reservation.workspace_id}:{reservation.currency}",
                            0,
                        )
                    )
                )
            )
            limit = db.scalar(
                select(budget.amount).where(
                    budget.workspace_id == reservation.workspace_id,
                    budget.currency == reservation.currency,
                )
            )
            if limit is None:
                raise BudgetExceeded
            used = db.scalar(
                select(
                    func.coalesce(
                        func.sum(
                            case(
                                (run.status == "settled", run.actual),
                                (run.status == "pending", run.reserved),
                                else_=0,
                            )
                        ),
                        0,
                    )
                ).where(
                    run.workspace_id == reservation.workspace_id,
                    run.currency == reservation.currency,
                )
            )
            if used is None or used + reservation.amount > limit:
                raise BudgetExceeded
            created = db.scalar(
                insert(reservations)
                .values(
                    workspace_id=reservation.workspace_id,
                    run_id=reservation.run_id,
                    currency=reservation.currency,
                    reserved=reservation.amount,
                    status="pending",
                )
                .on_conflict_do_nothing()
                .returning(run.run_id)
            )
            if created is None:
                raise RunAlreadyReserved

    async def release(self, reservation: Reservation) -> None:
        await asyncio.to_thread(self._finish, reservation, None)

    async def reconcile(self, reservation: Reservation, result: Generation) -> None:
        await asyncio.to_thread(self._finish, reservation, result)

    def _finish(self, reservation: Reservation, result: Generation | None) -> None:
        values: dict[str, object]
        if result is None:
            values = {"status": "released"}
        else:
            values = {
                "status": "settled" if result.cost is not None else "pending",
                "actual": result.cost,
                "model_id": result.model.id,
                "price_version": result.model.price.version,
                "input_tokens": result.usage.input_tokens if result.usage is not None else None,
                "output_tokens": result.usage.output_tokens if result.usage is not None else None,
            }
        with self.engine.begin() as db:
            db.execute(
                update(reservations)
                .where(
                    run.workspace_id == reservation.workspace_id,
                    run.run_id == reservation.run_id,
                    run.currency == reservation.currency,
                    run.reserved == reservation.amount,
                    run.status == "pending",
                )
                .values(**values)
            )
