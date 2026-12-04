"""Store task archiving without changing the prior task status."""

import sqlalchemy as sa
from alembic import op

revision = "0008_task_archive"
down_revision = "0007_task_organization"


def upgrade() -> None:
    op.add_column("tasks", sa.Column("archived_at", sa.DateTime(timezone=True)))
    op.create_index(
        "ix_tasks_workspace_archive_created",
        "tasks",
        ["workspace_id", "archived_at", "created_at", "id"],
    )
    op.execute("GRANT UPDATE (archived_at) ON tasks TO synapsex_runtime")


def downgrade() -> None:
    op.drop_index("ix_tasks_workspace_archive_created", table_name="tasks")
    op.drop_column("tasks", "archived_at")
