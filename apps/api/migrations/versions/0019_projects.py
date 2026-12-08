"""Store personal projects and their optional source order."""

from alembic import op
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Text,
    UniqueConstraint,
    Uuid,
)

revision = "0019_projects"
down_revision = "0018_crm_clients"


def upgrade() -> None:
    op.create_table(
        "projects",
        Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
        Column("id", Uuid, primary_key=True),
        Column("creator_id", Uuid, ForeignKey("users.id"), nullable=False),
        Column("order_id", Uuid),
        Column("creation_key", Uuid),
        Column("creation_digest", Text),
        Column("name", Text, nullable=False),
        Column("description", Text, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False),
        ForeignKeyConstraint(
            ["workspace_id", "order_id"],
            ["orders.workspace_id", "orders.id"],
            name="fk_project_order",
        ),
        UniqueConstraint("workspace_id", "order_id", name="uq_project_order"),
        UniqueConstraint("workspace_id", "creator_id", "creation_key", name="uq_project_creation"),
        CheckConstraint(
            "(order_id IS NULL AND creation_key IS NOT NULL AND creation_digest IS NOT NULL) OR "
            "(order_id IS NOT NULL AND creation_key IS NULL AND creation_digest IS NULL)",
            name="project_creation_source",
        ),
    )
    op.create_index(
        "ix_projects_creator_recent", "projects", ["workspace_id", "creator_id", "created_at", "id"]
    )
    op.execute("GRANT SELECT, INSERT ON projects TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("projects")
