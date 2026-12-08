"""Store workspace notes with versioned updates."""

from alembic import op
from sqlalchemy import BigInteger, Boolean, Column, Date, ForeignKey, Text, Uuid

revision = "0024_notes"
down_revision = "0023_project_members"


def upgrade() -> None:
    op.create_table(
        "notes",
        Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
        Column("id", Uuid, primary_key=True),
        Column("title", Text, nullable=False),
        Column("body", Text, nullable=False),
        Column("status", Text, nullable=False),
        Column("priority", Text, nullable=False),
        Column("due_date", Date),
        Column("pinned", Boolean, nullable=False),
        Column("version", BigInteger, nullable=False),
        Column("creation_digest", Text, nullable=False),
    )
    op.create_index("ix_notes_status_order", "notes", ["workspace_id", "status", "pinned", "id"])
    op.execute("GRANT SELECT, INSERT ON notes TO synapsex_runtime")
    op.execute(
        "GRANT UPDATE (title, body, status, priority, due_date, pinned, version) "
        "ON notes TO synapsex_runtime"
    )


def downgrade() -> None:
    op.drop_table("notes")
