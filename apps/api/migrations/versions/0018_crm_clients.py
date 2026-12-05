"""Add scoped CRM contacts and communication history."""

from alembic import op
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Text,
    Uuid,
)

revision = "0018_crm_clients"
down_revision = "0017_crm_orders"


def upgrade() -> None:
    op.create_table(
        "clients",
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
    )

    op.create_table(
        "client_notes",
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
    )

    op.create_index("ix_clients_kind", "clients", ["workspace_id", "kind", "id"])
    op.create_index(
        "ix_client_notes_recent", "client_notes", ["workspace_id", "client_id", "created_at", "id"]
    )
    op.execute("GRANT SELECT, INSERT ON clients, client_notes TO synapsex_runtime")
    op.execute(
        "GRANT UPDATE (name, kind, status, company, niche, source, "
        "contacts, message_template, version) "
        "ON clients TO synapsex_runtime"
    )


def downgrade() -> None:
    op.drop_table("client_notes")
    op.drop_table("clients")
