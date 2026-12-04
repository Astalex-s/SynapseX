"""Distinguish inbox links and preserve them when creating tasks."""

import sqlalchemy as sa
from alembic import op

revision = "0005_inbox_links"
down_revision = "0004_tasks"


def upgrade() -> None:
    op.add_column(
        "inbox_items",
        sa.Column("kind", sa.Text(), nullable=False, server_default=sa.text("'text'")),
    )
    op.create_check_constraint("inbox_item_kind", "inbox_items", "kind IN ('text', 'link')")
    op.add_column("tasks", sa.Column("source_url", sa.Text(), nullable=True))
    op.execute("GRANT UPDATE (kind) ON inbox_items TO synapsex_runtime")


def downgrade() -> None:
    op.drop_column("tasks", "source_url")
    op.drop_constraint("inbox_item_kind", "inbox_items", type_="check")
    op.drop_column("inbox_items", "kind")
