"""Store workspace tasks with a reference to their source inbox entry."""

import sqlalchemy as sa
from alembic import op

revision = "0004_tasks"
down_revision = "0003_vault"


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("source_inbox_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("due_date", sa.Date()),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "source_inbox_id"],
            ["inbox_items.workspace_id", "inbox_items.id"],
            name="fk_task_source_inbox",
        ),
        sa.UniqueConstraint("workspace_id", "source_inbox_id", name="uq_task_source_inbox"),
        sa.CheckConstraint("char_length(title) BETWEEN 1 AND 200", name="task_title_length"),
        sa.CheckConstraint("status IN ('open', 'completed')", name="task_status"),
        sa.CheckConstraint(
            "version > 0 AND updated_at >= created_at", name="task_version_and_time"
        ),
    )
    op.create_index("ix_tasks_workspace_id", "tasks", ["workspace_id", "id"])
    op.create_index("ix_tasks_workspace_due", "tasks", ["workspace_id", "due_date", "id"])
    op.execute("GRANT SELECT, INSERT ON tasks TO synapsex_runtime")
    op.execute("GRANT UPDATE (status, due_date, version, updated_at) ON tasks TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("tasks")
