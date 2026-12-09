"""Version case drafts and keep public snapshots separate."""

from alembic import op
from sqlalchemy import BigInteger, Column, ForeignKeyConstraint, Text, Uuid, text

revision = "0031_portfolio_publication"
down_revision = "0030_portfolio_drafts"


def upgrade() -> None:
    op.add_column(
        "portfolio_drafts", Column("version", BigInteger, nullable=False, server_default=text("1"))
    )
    op.execute("GRANT UPDATE (title, body, version) ON portfolio_drafts TO synapsex_runtime")
    op.create_table(
        "portfolio_publications",
        Column("id", Uuid, primary_key=True),
        Column("workspace_id", Uuid, nullable=False),
        Column("project_id", Uuid, nullable=False),
        Column("title", Text, nullable=False),
        Column("body", Text, nullable=False),
        ForeignKeyConstraint(
            ["workspace_id", "project_id"],
            ["portfolio_drafts.workspace_id", "portfolio_drafts.project_id"],
            name="fk_publication_draft",
        ),
    )
    op.create_unique_constraint(
        "uq_publication_project", "portfolio_publications", ["workspace_id", "project_id"]
    )
    op.execute("GRANT SELECT, INSERT, DELETE ON portfolio_publications TO synapsex_runtime")
    op.execute("GRANT UPDATE (title, body) ON portfolio_publications TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("portfolio_publications")
    op.execute("REVOKE UPDATE (title, body, version) ON portfolio_drafts FROM synapsex_runtime")
    op.drop_column("portfolio_drafts", "version")
