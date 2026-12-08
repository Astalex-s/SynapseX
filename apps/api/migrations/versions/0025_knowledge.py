"""Store immutable versions of workspace knowledge articles."""

from alembic import op
from sqlalchemy import BigInteger, Column, ForeignKey, ForeignKeyConstraint, Text, Uuid
from sqlalchemy.dialects.postgresql import ARRAY

revision = "0025_knowledge"
down_revision = "0024_notes"


def upgrade() -> None:
    op.create_table(
        "knowledge_items",
        Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
        Column("id", Uuid, primary_key=True),
        Column("version", BigInteger, nullable=False),
        Column("creation_digest", Text, nullable=False),
    )
    op.create_table(
        "knowledge_versions",
        Column("workspace_id", Uuid, primary_key=True),
        Column("item_id", Uuid, primary_key=True),
        Column("version", BigInteger, primary_key=True),
        Column("title", Text, nullable=False),
        Column("body", Text, nullable=False),
        Column("category", Text, nullable=False),
        Column("tags", ARRAY(Text), nullable=False),
        ForeignKeyConstraint(
            ["workspace_id", "item_id"],
            ["knowledge_items.workspace_id", "knowledge_items.id"],
            name="fk_knowledge_version_item",
        ),
    )
    op.execute("GRANT SELECT, INSERT ON knowledge_items, knowledge_versions TO synapsex_runtime")
    op.execute("GRANT UPDATE (version) ON knowledge_items TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("knowledge_versions")
    op.drop_table("knowledge_items")
