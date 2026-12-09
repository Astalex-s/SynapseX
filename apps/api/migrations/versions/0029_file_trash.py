"""Support reversible removal and retention of workspace files."""

from alembic import op
from sqlalchemy import Column, DateTime

revision = "0029_file_trash"
down_revision = "0028_file_links"


def upgrade() -> None:
    op.add_column("files", Column("trashed_at", DateTime(timezone=True)))
    op.execute("GRANT UPDATE (trashed_at), DELETE ON files TO synapsex_runtime")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (trashed_at), DELETE ON files FROM synapsex_runtime")
    op.drop_column("files", "trashed_at")
