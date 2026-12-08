"""Associate existing workspace tasks with projects."""

from alembic import op
from sqlalchemy import Column, Uuid

revision = "0020_task_projects"
down_revision = "0019_projects"


def upgrade() -> None:
    op.add_column("tasks", Column("project_id", Uuid))
    op.create_foreign_key(
        "fk_task_project",
        "tasks",
        "projects",
        ["workspace_id", "project_id"],
        ["workspace_id", "id"],
    )
    op.create_index("ix_tasks_workspace_project", "tasks", ["workspace_id", "project_id"])
    op.execute("GRANT UPDATE (project_id) ON tasks TO synapsex_runtime")


def downgrade() -> None:
    op.execute("REVOKE UPDATE (project_id) ON tasks FROM synapsex_runtime")
    op.drop_index("ix_tasks_workspace_project", table_name="tasks")
    op.drop_constraint("fk_task_project", "tasks", type_="foreignkey")
    op.drop_column("tasks", "project_id")
