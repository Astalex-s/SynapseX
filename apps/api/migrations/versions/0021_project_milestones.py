"""Store project milestones and their completion state."""

from alembic import op
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKeyConstraint,
    Text,
    Uuid,
)

revision = "0021_project_milestones"
down_revision = "0020_task_projects"


def upgrade() -> None:
    op.create_table(
        "project_milestones",
        Column("workspace_id", Uuid, primary_key=True),
        Column("project_id", Uuid, primary_key=True),
        Column("id", Uuid, primary_key=True),
        Column("title", Text, nullable=False),
        Column("due_date", Date),
        Column("completed_at", DateTime(timezone=True)),
        Column("created_at", DateTime(timezone=True), nullable=False),
        Column("updated_at", DateTime(timezone=True), nullable=False),
        Column("version", BigInteger, nullable=False),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_milestone_project",
        ),
        CheckConstraint("char_length(title) BETWEEN 1 AND 200", name="milestone_title"),
        CheckConstraint("version > 0 AND updated_at >= created_at", name="milestone_version"),
    )
    op.create_index(
        "ix_milestones_project_recent",
        "project_milestones",
        ["workspace_id", "project_id", "created_at", "id"],
    )
    op.execute("GRANT SELECT, INSERT ON project_milestones TO synapsex_runtime")
    op.execute(
        "GRANT UPDATE (completed_at, updated_at, version) ON project_milestones TO synapsex_runtime"
    )


def downgrade() -> None:
    op.drop_table("project_milestones")
