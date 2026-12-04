from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    LargeBinary,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

from synapsex.identity.schema import metadata

inbox_items = Table(
    "inbox_items",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("workspace_id", Uuid, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False),
    Column("created_by", Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    Column("body", Text, nullable=False),
    Column("version", BigInteger, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("workspace_id", "id", name="uq_inbox_items_workspace_id_id"),
    CheckConstraint("char_length(body) BETWEEN 1 AND 500", name="inbox_body_length"),
    CheckConstraint("version > 0", name="inbox_version_positive"),
    CheckConstraint("updated_at >= created_at", name="inbox_timestamp_order"),
)
Index(
    "ix_inbox_items_workspace_created_id",
    inbox_items.c.workspace_id,
    inbox_items.c.created_at.desc(),
    inbox_items.c.id.desc(),
)

inbox_creations = Table(
    "inbox_creations",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("actor_id", Uuid, ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True),
    Column("idempotency_key", Uuid, primary_key=True),
    Column("item_id", Uuid, nullable=False),
    Column("body_digest", LargeBinary, nullable=False),
    Column("response", JSONB, nullable=False),
    CheckConstraint("octet_length(body_digest) = 32", name="inbox_creation_digest_length"),
    ForeignKeyConstraint(
        ["workspace_id", "item_id"],
        ["inbox_items.workspace_id", "inbox_items.id"],
        name="fk_inbox_creation_item",
        deferrable=True,
        initially="DEFERRED",
    ),
)
Index(
    "ix_inbox_creations_workspace_item", inbox_creations.c.workspace_id, inbox_creations.c.item_id
)
