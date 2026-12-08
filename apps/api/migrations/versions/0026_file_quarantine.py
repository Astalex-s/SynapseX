"""Track quarantined workspace uploads."""

from alembic import op
from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, Text, Uuid

revision = "0026_file_quarantine"
down_revision = "0025_knowledge"


def upgrade() -> None:
    op.create_table(
        "files",
        Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
        Column("id", Uuid, primary_key=True),
        Column("name", Text, nullable=False),
        Column("media_type", Text, nullable=False),
        Column("size", BigInteger, nullable=False),
        Column("sha256", Text, nullable=False),
        Column("storage_key", Uuid, nullable=False, unique=True),
        Column("created_at", DateTime(timezone=True), nullable=False),
    )
    op.execute("GRANT SELECT, INSERT ON files TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("files")
