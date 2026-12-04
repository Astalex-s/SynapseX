"""Create separate stores for credentials, AI keys and append-only audit."""

import sqlalchemy as sa
from alembic import op

revision = "0003_vault"
down_revision = "0002_inbox"


def upgrade() -> None:
    for name in ("vault_entries", "ai_keys"):
        op.create_table(
            name,
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
            sa.Column("label", sa.Text(), nullable=False),
            sa.Column("ciphertext", sa.LargeBinary(), nullable=False),
            sa.Column("nonce", sa.LargeBinary(), nullable=False),
            sa.Column("key_version", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("key_version", "nonce", name=f"uq_{name}_key_nonce"),
            sa.CheckConstraint(
                "octet_length(nonce) = 12 AND key_version > 0", name=f"ck_{name}_key"
            ),
        )
        op.create_index(f"ix_{name}_workspace_id", name, ["workspace_id", "id"])
    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("actor_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("object_id", sa.Uuid(), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "action IN ('vault.create', 'vault.reveal', 'ai_key.create')", name="audit_action"
        ),
        sa.CheckConstraint("result IN ('success', 'denied', 'error')", name="audit_result"),
    )
    op.create_index("ix_audit_events_workspace_id", "audit_events", ["workspace_id", "id"])
    op.execute("GRANT SELECT, INSERT ON vault_entries, audit_events TO synapsex_runtime")
    op.execute("GRANT INSERT ON ai_keys TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("audit_events")
    op.drop_table("ai_keys")
    op.drop_table("vault_entries")
