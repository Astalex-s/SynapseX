"""Persist Pomodoro sessions and their elapsed active time."""

import sqlalchemy as sa
from alembic import op

revision = "0015_focus_sessions"
down_revision = "0014_event_reminders"


def upgrade() -> None:
    op.create_table(
        "focus_sessions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("task_id", sa.Uuid()),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("planned_seconds", sa.Integer(), nullable=False),
        sa.Column("elapsed_ms", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("active_since", sa.DateTime(timezone=True)),
        sa.Column("ended_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "task_id"],
            ["tasks.workspace_id", "tasks.id"],
            name="fk_focus_task",
        ),
        sa.CheckConstraint(
            "kind IN ('focus', 'break') AND (kind = 'focus' OR task_id IS NULL)",
            name="focus_kind",
        ),
        sa.CheckConstraint(
            "planned_seconds BETWEEN 60 AND 10800 "
            "AND elapsed_ms BETWEEN 0 AND planned_seconds * 1000",
            name="focus_duration",
        ),
        sa.CheckConstraint(
            "version > 0 AND (ended_at IS NULL "
            "OR (active_since IS NULL AND ended_at >= started_at)) "
            "AND (active_since IS NULL OR active_since >= started_at)",
            name="focus_state",
        ),
    )
    op.create_index(
        "uq_focus_active_person",
        "focus_sessions",
        ["workspace_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
    )
    op.create_index(
        "ix_focus_history",
        "focus_sessions",
        ["workspace_id", "user_id", "started_at", "id"],
    )
    op.execute("GRANT SELECT, INSERT ON focus_sessions TO synapsex_runtime")
    op.execute(
        "GRANT UPDATE (elapsed_ms, active_since, ended_at, version) "
        "ON focus_sessions TO synapsex_runtime"
    )


def downgrade() -> None:
    op.drop_table("focus_sessions")
