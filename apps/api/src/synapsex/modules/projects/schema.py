from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
)

from synapsex.identity.schema import metadata

projects = Table(
    "projects",
    metadata,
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
        ["workspace_id", "order_id"], ["orders.workspace_id", "orders.id"], name="fk_project_order"
    ),
    UniqueConstraint("workspace_id", "order_id", name="uq_project_order"),
    UniqueConstraint("workspace_id", "creator_id", "creation_key", name="uq_project_creation"),
    CheckConstraint(
        "(order_id IS NULL AND creation_key IS NOT NULL AND creation_digest IS NOT NULL) OR "
        "(order_id IS NOT NULL AND creation_key IS NULL AND creation_digest IS NULL)",
        name="project_creation_source",
    ),
    Index("ix_projects_creator_recent", "workspace_id", "creator_id", "created_at", "id"),
)
