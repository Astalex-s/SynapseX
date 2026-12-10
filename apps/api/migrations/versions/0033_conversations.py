"""Store private workspace conversations and their messages."""

from alembic import op
from sqlalchemy import BigInteger, Column, ForeignKey, ForeignKeyConstraint, Identity, Text, Uuid

revision = "0033_conversations"
down_revision = "0032_ai_budget"


def upgrade() -> None:
    op.create_table(
        "conversations",
        Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
        Column("actor_id", Uuid, ForeignKey("users.id"), primary_key=True),
        Column("id", Uuid, primary_key=True),
        Column("title", Text, nullable=False),
    )
    op.create_table(
        "conversation_messages",
        Column("workspace_id", Uuid, primary_key=True),
        Column("actor_id", Uuid, primary_key=True),
        Column("conversation_id", Uuid, primary_key=True),
        Column("id", Uuid, primary_key=True),
        Column("position", BigInteger, Identity(always=True), nullable=False),
        Column("body", Text, nullable=False),
        ForeignKeyConstraint(
            ["workspace_id", "actor_id", "conversation_id"],
            ["conversations.workspace_id", "conversations.actor_id", "conversations.id"],
            name="fk_message_conversation",
        ),
    )
    op.create_index(
        "ix_conversation_message_position",
        "conversation_messages",
        ["workspace_id", "actor_id", "conversation_id", "position"],
        unique=True,
    )
    op.execute("GRANT SELECT, INSERT ON conversations, conversation_messages TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("conversation_messages")
    op.drop_table("conversations")
