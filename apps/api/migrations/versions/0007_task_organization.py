"""Add task start dates, same-workspace parents and per-task tags."""

import sqlalchemy as sa
from alembic import op

revision = "0007_task_organization"
down_revision = "0006_task_details"


def upgrade() -> None:
    op.add_column("tasks", sa.Column("start_date", sa.Date()))
    op.add_column("tasks", sa.Column("parent_id", sa.Uuid()))
    op.create_unique_constraint("uq_tasks_workspace_id_id", "tasks", ["workspace_id", "id"])
    op.create_foreign_key(
        "fk_task_parent", "tasks", "tasks", ["workspace_id", "parent_id"], ["workspace_id", "id"]
    )
    op.create_check_constraint("task_not_own_parent", "tasks", "parent_id <> id")
    op.create_index("ix_tasks_workspace_parent", "tasks", ["workspace_id", "parent_id"])
    op.create_index("ix_tasks_workspace_start", "tasks", ["workspace_id", "start_date", "id"])
    op.create_table(
        "task_tags",
        sa.Column("workspace_id", sa.Uuid(), primary_key=True),
        sa.Column("task_id", sa.Uuid(), primary_key=True),
        sa.Column("tag", sa.Text(), primary_key=True),
        sa.ForeignKeyConstraint(
            ["workspace_id", "task_id"], ["tasks.workspace_id", "tasks.id"], name="fk_task_tag_task"
        ),
        sa.CheckConstraint("char_length(tag) BETWEEN 1 AND 32", name="task_tag_length"),
    )
    op.create_index("ix_task_tags_lookup", "task_tags", ["workspace_id", "tag", "task_id"])
    op.execute("GRANT UPDATE (start_date, parent_id) ON tasks TO synapsex_runtime")
    op.execute("GRANT SELECT, INSERT, DELETE ON task_tags TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("task_tags")
    op.drop_index("ix_tasks_workspace_start", table_name="tasks")
    op.drop_index("ix_tasks_workspace_parent", table_name="tasks")
    op.drop_constraint("task_not_own_parent", "tasks", type_="check")
    op.drop_constraint("fk_task_parent", "tasks", type_="foreignkey")
    op.drop_constraint("uq_tasks_workspace_id_id", "tasks", type_="unique")
    op.drop_column("tasks", "parent_id")
    op.drop_column("tasks", "start_date")
