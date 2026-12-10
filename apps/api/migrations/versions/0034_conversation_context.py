"""Link private conversations to orders or projects within their workspace."""

from alembic import op
from sqlalchemy import Column, Uuid

revision = "0034_conversation_context"
down_revision = "0033_conversations"


def upgrade() -> None:
    op.add_column("conversations", Column("order_id", Uuid))
    op.add_column("conversations", Column("project_id", Uuid))
    op.create_check_constraint(
        "conversation_single_context", "conversations", "order_id IS NULL OR project_id IS NULL"
    )
    op.create_foreign_key(
        "fk_conversation_order",
        "conversations",
        "orders",
        ["workspace_id", "order_id"],
        ["workspace_id", "id"],
    )
    op.create_foreign_key(
        "fk_conversation_project",
        "conversations",
        "projects",
        ["workspace_id", "project_id"],
        ["workspace_id", "id"],
    )
    op.create_index(
        "ix_conversation_context",
        "conversations",
        ["workspace_id", "actor_id", "order_id", "project_id", "id"],
    )


def downgrade() -> None:
    # Dropping the links would expose scoped history through the general chat in the old API.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (
                SELECT 1 FROM conversations WHERE order_id IS NOT NULL OR project_id IS NOT NULL
            ) THEN
                RAISE EXCEPTION 'Cannot downgrade while contextual conversations exist';
            END IF;
        END $$;
    """)
    op.drop_index("ix_conversation_context", table_name="conversations")
    op.drop_constraint("fk_conversation_project", "conversations", type_="foreignkey")
    op.drop_constraint("fk_conversation_order", "conversations", type_="foreignkey")
    op.drop_constraint("conversation_single_context", "conversations", type_="check")
    op.drop_column("conversations", "project_id")
    op.drop_column("conversations", "order_id")
