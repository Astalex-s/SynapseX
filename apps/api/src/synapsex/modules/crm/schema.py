from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    Table,
    Text,
    Uuid,
)

from synapsex.identity.schema import metadata

orders = Table(
    "orders",
    metadata,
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
    CheckConstraint("quoted_amount >= 0 AND commission >= 0 AND tax >= 0", name="order_amounts"),
    Index("ix_orders_recent", "workspace_id", "created_at", "id"),
    Index("ix_orders_status_recent", "workspace_id", "status", "created_at", "id"),
)

order_status_history = Table(
    "order_status_history",
    metadata,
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

clients = Table(
    "clients",
    metadata,
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("name", Text, nullable=False),
    Column("kind", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("company", Text, nullable=False),
    Column("niche", Text, nullable=False),
    Column("source", Text, nullable=False),
    Column("contacts", Text, nullable=False),
    Column("message_template", Text, nullable=False),
    Column("creation_digest", Text, nullable=False),
    Column("version", BigInteger, nullable=False),
    CheckConstraint("kind IN ('lead', 'client')", name="client_kind"),
    CheckConstraint(
        "status IN ('new', 'contacted', 'active', 'inactive', 'archived')", name="client_status"
    ),
    CheckConstraint("version > 0", name="client_version"),
    Index("ix_clients_kind", "workspace_id", "kind", "id"),
)

client_notes = Table(
    "client_notes",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("client_id", Uuid, primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("actor_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("body", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    ForeignKeyConstraint(
        ["workspace_id", "client_id"],
        ["clients.workspace_id", "clients.id"],
        name="fk_client_note_client",
    ),
    Index("ix_client_notes_recent", "workspace_id", "client_id", "created_at", "id"),
)
