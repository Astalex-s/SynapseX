"""Extend task details while keeping the original inbox text immutable."""

import sqlalchemy as sa
from alembic import op

revision = "0006_task_details"
down_revision = "0005_inbox_links"


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column("priority", sa.Text(), nullable=False, server_default=sa.text("'normal'")),
    )
    op.add_column("tasks", sa.Column("estimate_seconds", sa.Integer()))
    op.add_column("tasks", sa.Column("source_text", sa.Text()))
    op.execute("UPDATE tasks SET source_text = description WHERE source_inbox_id IS NOT NULL")
    op.create_check_constraint("task_priority", "tasks", "priority IN ('low', 'normal', 'high')")
    op.create_check_constraint(
        "task_estimate",
        "tasks",
        "estimate_seconds BETWEEN 60 AND 35996400 AND estimate_seconds % 60 = 0",
    )
    op.create_check_constraint(
        "task_description_length", "tasks", "char_length(description) <= 5000"
    )
    op.execute(
        "GRANT UPDATE (title, description, priority, estimate_seconds) ON tasks TO synapsex_runtime"
    )


def downgrade() -> None:
    op.execute("REVOKE UPDATE (title, description) ON tasks FROM synapsex_runtime")
    op.drop_constraint("task_description_length", "tasks", type_="check")
    op.drop_constraint("task_estimate", "tasks", type_="check")
    op.drop_constraint("task_priority", "tasks", type_="check")
    op.drop_column("tasks", "source_text")
    op.drop_column("tasks", "estimate_seconds")
    op.drop_column("tasks", "priority")
