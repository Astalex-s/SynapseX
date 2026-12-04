"""Store workspace inbox entries and transactional creation receipts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002_inbox"
down_revision = "0001_identity"


def upgrade() -> None:
    op.create_table(
        "inbox_items",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_by", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "id", name="uq_inbox_items_workspace_id_id"),
        sa.CheckConstraint("char_length(body) BETWEEN 1 AND 500", name="inbox_body_length"),
        sa.CheckConstraint("version > 0", name="inbox_version_positive"),
        sa.CheckConstraint("updated_at >= created_at", name="inbox_timestamp_order"),
    )
    op.create_index(
        "ix_inbox_items_workspace_created_id",
        "inbox_items",
        ["workspace_id", sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_table(
        "inbox_creations",
        sa.Column("workspace_id", sa.Uuid(), primary_key=True),
        sa.Column(
            "actor_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
        ),
        sa.Column("idempotency_key", sa.Uuid(), primary_key=True),
        sa.Column("item_id", sa.Uuid(), nullable=False),
        sa.Column("body_digest", sa.LargeBinary(), nullable=False),
        sa.Column("response", JSONB(), nullable=False),
        sa.CheckConstraint("octet_length(body_digest) = 32", name="inbox_creation_digest_length"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "item_id"],
            ["inbox_items.workspace_id", "inbox_items.id"],
            name="fk_inbox_creation_item",
            deferrable=True,
            initially="DEFERRED",
        ),
    )
    op.create_index(
        "ix_inbox_creations_workspace_item", "inbox_creations", ["workspace_id", "item_id"]
    )
    op.execute("GRANT SELECT, INSERT ON inbox_items, inbox_creations TO synapsex_runtime")
    op.execute("GRANT UPDATE (body, version, updated_at) ON inbox_items TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("inbox_creations")
    op.drop_table("inbox_items")
