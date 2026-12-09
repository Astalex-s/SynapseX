"""Track project completion and private portfolio drafts."""

from alembic import op
from sqlalchemy import Column, DateTime, ForeignKeyConstraint, Text, Uuid

revision = "0030_portfolio_drafts"
down_revision = "0029_file_trash"


def upgrade() -> None:
    op.add_column("projects", Column("completed_at", DateTime(timezone=True)))
    op.execute("GRANT UPDATE (completed_at) ON projects TO synapsex_runtime")
    op.create_table(
        "portfolio_drafts",
        Column("workspace_id", Uuid, primary_key=True),
        Column("project_id", Uuid, primary_key=True),
        Column("title", Text, nullable=False),
        Column("body", Text, nullable=False),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["projects.workspace_id", "projects.id"],
            name="fk_portfolio_draft_project",
        ),
    )
    op.execute("GRANT SELECT, INSERT ON portfolio_drafts TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("portfolio_drafts")
    op.execute("REVOKE UPDATE (completed_at) ON projects FROM synapsex_runtime")
    op.drop_column("projects", "completed_at")
