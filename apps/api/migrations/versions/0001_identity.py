"""Create the first identity tables."""

from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision = "0001_identity"
down_revision = None


def timestamps() -> tuple[sa.Column[datetime], sa.Column[datetime]]:
    return (
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.Text(), nullable=False, unique=True),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("disabled_at", sa.DateTime(timezone=True)),
        *timestamps(),
        sa.CheckConstraint("email = lower(btrim(email))", name="normalized_email"),
    )
    op.create_table(
        "workspaces",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        *timestamps(),
    )
    op.create_table(
        "memberships",
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey("workspaces.id", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True
        ),
        sa.Column("role", sa.Text(), nullable=False),
        *timestamps(),
        sa.CheckConstraint(
            "role IN ('owner', 'admin', 'member', 'viewer')", name="membership_role"
        ),
    )
    op.create_index("ix_memberships_user_workspace", "memberships", ["user_id", "workspace_id"])
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("token_digest", sa.LargeBinary(), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("octet_length(token_digest) = 32", name="session_digest_length"),
        sa.CheckConstraint("expires_at > created_at", name="session_expiry"),
        sa.CheckConstraint("revoked_at >= created_at", name="session_revocation"),
    )
    op.create_index("ix_sessions_user_id", "sessions", ["user_id"])
    op.create_index("ix_sessions_expires_at", "sessions", ["expires_at"])
    # The migration account owns the schema, and the web process gets limited DML grants.
    op.execute("GRANT SELECT ON users, workspaces, memberships, sessions TO synapsex_runtime")
    op.execute("GRANT INSERT, UPDATE ON sessions TO synapsex_runtime")


def downgrade() -> None:
    op.drop_table("sessions")
    op.drop_table("memberships")
    op.drop_table("workspaces")
    op.drop_table("users")
