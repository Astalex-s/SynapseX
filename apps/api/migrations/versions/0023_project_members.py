"""Grant existing workspace members read access to selected projects."""

from alembic import op
from sqlalchemy import Column, ForeignKeyConstraint, Uuid

revision = "0023_project_members"
down_revision = "0022_project_archive"


def upgrade() -> None:
    op.create_table(
        "project_members",
        Column("workspace_id", Uuid, primary_key=True),
        Column("project_id", Uuid, primary_key=True),
        Column("user_id", Uuid, primary_key=True),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]
        ),
        ForeignKeyConstraint(
            ["workspace_id", "user_id"],
            ["memberships.workspace_id", "memberships.user_id"],
            ondelete="CASCADE",
        ),
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON project_members TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("project_members")
