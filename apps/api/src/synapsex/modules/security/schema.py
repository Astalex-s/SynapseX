from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)

from synapsex.identity.schema import metadata


def secret_table(name: str) -> Table:
    return Table(
        name,
        metadata,
        Column("id", Uuid, primary_key=True),
        Column("workspace_id", Uuid, ForeignKey("workspaces.id"), nullable=False),
        Column("label", Text, nullable=False),
        Column("ciphertext", LargeBinary, nullable=False),
        Column("nonce", LargeBinary, nullable=False),
        Column("key_version", Integer, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        UniqueConstraint("key_version", "nonce", name=f"uq_{name}_key_nonce"),
        CheckConstraint("octet_length(nonce) = 12 AND key_version > 0", name=f"ck_{name}_key"),
        Index(f"ix_{name}_workspace_id", "workspace_id", "id"),
    )


vault_entries = secret_table("vault_entries")
ai_keys = secret_table("ai_keys")
audit_events = Table(
    "audit_events",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), nullable=False),
    Column("actor_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("action", Text, nullable=False),
    Column("object_id", Uuid, nullable=False),
    Column("result", Text, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        "action IN ('vault.create', 'vault.reveal', 'ai_key.create')", name="audit_action"
    ),
    CheckConstraint("result IN ('success', 'denied', 'error')", name="audit_result"),
    Index("ix_audit_events_workspace_id", "workspace_id", "id"),
)
