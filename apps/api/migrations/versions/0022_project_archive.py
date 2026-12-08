"""Preserve project relationships when archiving."""

from alembic import op
from sqlalchemy import BigInteger, Column, DateTime, text

revision = "0022_project_archive"
down_revision = "0021_project_milestones"


def upgrade() -> None:
    op.add_column("projects", Column("archived_at", DateTime(timezone=True)))
    op.add_column(
        "projects", Column("version", BigInteger, nullable=False, server_default=text("1"))
    )
    op.execute("GRANT UPDATE (archived_at, version) ON projects TO synapsex_runtime")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (archived_at, version) ON projects FROM synapsex_runtime")
    op.drop_column("projects", "version")
    op.drop_column("projects", "archived_at")
