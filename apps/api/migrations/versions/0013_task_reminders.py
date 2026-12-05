"""Store task reminder schedules and their delivery state."""

import sqlalchemy as sa
from alembic import op

revision = "0013_task_reminders"
down_revision = "0012_calendar_series_split"


def upgrade() -> None:
    op.create_table(
        "task_reminders",
        sa.Column("workspace_id", sa.Uuid(), primary_key=True),
        sa.Column("task_id", sa.Uuid(), primary_key=True),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True)),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        sa.Column("delivered", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.ForeignKeyConstraint(
            ["workspace_id", "task_id"],
            ["tasks.workspace_id", "tasks.id"],
            name="fk_task_reminder_task",
        ),
        sa.CheckConstraint(
            "NOT delivered OR (scheduled_at IS NOT NULL AND processed_at >= scheduled_at "
            "AND processed_at IS NOT NULL)",
            name="task_reminder_delivery",
        ),
    )
    op.create_index(
        "ix_task_reminders_pending",
        "task_reminders",
        ["scheduled_at"],
        postgresql_where=sa.text("processed_at IS NULL AND scheduled_at IS NOT NULL"),
    )
    op.create_index(
        "ix_task_reminders_delivered",
        "task_reminders",
        ["workspace_id", "user_id", "processed_at", "task_id"],
        postgresql_where=sa.text("delivered IS TRUE"),
    )
    op.execute("GRANT SELECT, INSERT ON task_reminders TO synapsex_runtime")
    op.execute(
        "GRANT UPDATE (scheduled_at, processed_at, delivered) ON task_reminders TO synapsex_runtime"
    )


def downgrade() -> None:
    op.drop_table("task_reminders")
