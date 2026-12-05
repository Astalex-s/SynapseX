"""Add scoped CRM orders and status history."""

from alembic import op
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Numeric,
    Text,
    Uuid,
)

revision = "0017_crm_orders"
down_revision = "0016_focus_corrections"


def upgrade() -> None:
    op.create_table(
        "orders",
        Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
        Column("id", Uuid, primary_key=True),
        Column("title", Text, nullable=False),
        Column("platform", Text, nullable=False),
        Column("description", Text, nullable=False),
        Column("source_url", Text),
        Column("response_text", Text, nullable=False),
        Column("comment", Text, nullable=False),
        Column("source_at", DateTime(timezone=True)),
        Column("quoted_amount", Numeric(18, 4)),
        Column("commission", Numeric(18, 4)),
        Column("tax", Numeric(18, 4)),
        Column("currency", Text, nullable=False),
        Column("status", Text, nullable=False),
        Column("creation_digest", Text, nullable=False),
        Column("version", BigInteger, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("updated_at", DateTime(timezone=True), nullable=False),
        CheckConstraint("version > 0 AND updated_at >= created_at", name="order_version"),
        CheckConstraint("currency ~ '^[A-Z]{3}$'", name="order_currency"),
        CheckConstraint(
            "quoted_amount >= 0 AND commission >= 0 AND tax >= 0", name="order_amounts"
        ),
    )

    op.create_table(
        "order_status_history",
        Column("workspace_id", Uuid, primary_key=True),
        Column("order_id", Uuid, primary_key=True),
        Column("version", BigInteger, primary_key=True),
        Column("actor_id", Uuid, ForeignKey("users.id"), nullable=False),
        Column("previous_status", Text),
        Column("status", Text, nullable=False),
        Column("changed_at", DateTime(timezone=True), nullable=False),
        ForeignKeyConstraint(
            ["workspace_id", "order_id"],
            ["orders.workspace_id", "orders.id"],
            name="fk_order_status_history_order",
        ),
    )

    op.create_index("ix_orders_recent", "orders", ["workspace_id", "created_at", "id"])
    op.create_index(
        "ix_orders_status_recent", "orders", ["workspace_id", "status", "created_at", "id"]
    )
    op.execute("GRANT SELECT, INSERT ON orders, order_status_history TO synapsex_runtime")
    op.execute(
        "GRANT UPDATE (title, platform, description, source_url, response_text, comment, "
        "source_at, quoted_amount, commission, tax, currency, status, version, updated_at) "
        "ON orders TO synapsex_runtime"
    )


def downgrade() -> None:
    op.drop_table("order_status_history")
    op.drop_table("orders")
