"""Track AI limits and reservations separately from user finances."""

from alembic import op
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    ForeignKey,
    ForeignKeyConstraint,
    Numeric,
    Text,
    Uuid,
)

revision = "0032_ai_budget"
down_revision = "0031_portfolio_publication"


def upgrade() -> None:
    op.create_table(
        "ai_budgets",
        Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
        Column("currency", Text, primary_key=True),
        Column("amount", Numeric(), nullable=False),
        CheckConstraint("amount >= 0 AND currency ~ '^[A-Z]{3}$'", name="ai_budget_valid"),
    )
    op.create_table(
        "ai_reservations",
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
        CheckConstraint(
            "status IN ('pending', 'settled', 'released')", name="ai_reservation_status"
        ),
    )
    op.create_index("ix_ai_reservations_currency", "ai_reservations", ["workspace_id", "currency"])
    op.execute("GRANT SELECT ON ai_budgets TO synapsex_runtime")
    op.execute("GRANT SELECT, INSERT ON ai_reservations TO synapsex_runtime")
    op.execute(
        "GRANT UPDATE (actual, status, model_id, price_version, input_tokens, output_tokens) "
        "ON ai_reservations TO synapsex_runtime"
    )


def downgrade() -> None:
    op.drop_table("ai_reservations")
    op.drop_table("ai_budgets")
