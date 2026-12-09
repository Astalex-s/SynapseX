from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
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
    Column("archived_at", DateTime(timezone=True)),
    Column("completed_at", DateTime(timezone=True)),
    Column("version", BigInteger, nullable=False, server_default=text("1")),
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

portfolio_drafts = Table(
    "portfolio_drafts",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("project_id", Uuid, primary_key=True),
    Column("title", Text, nullable=False),
    Column("body", Text, nullable=False),
    Column("version", BigInteger, nullable=False, server_default=text("1")),
    ForeignKeyConstraint(
        ["workspace_id", "project_id"],
        ["projects.workspace_id", "projects.id"],
        name="fk_portfolio_draft_project",
    ),
)

portfolio_publications = Table(
    "portfolio_publications",
    metadata,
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
    UniqueConstraint("workspace_id", "project_id", name="uq_publication_project"),
)

project_milestones = Table(
    "project_milestones",
    metadata,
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
    Index("ix_milestones_project_recent", "workspace_id", "project_id", "created_at", "id"),
)

project_members = Table(
    "project_members",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("project_id", Uuid, primary_key=True),
    Column("user_id", Uuid, primary_key=True),
    ForeignKeyConstraint(["workspace_id", "project_id"], ["projects.workspace_id", "projects.id"]),
    ForeignKeyConstraint(
        ["workspace_id", "user_id"],
        ["memberships.workspace_id", "memberships.user_id"],
        ondelete="CASCADE",
    ),
)
