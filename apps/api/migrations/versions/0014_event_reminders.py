"""Schedule personal reminders for events and individual recurring occurrences."""

import sqlalchemy as sa
from alembic import op

revision = "0014_event_reminders"
down_revision = "0013_task_reminders"


def upgrade() -> None:
    op.create_table(
        "event_reminders",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("original_starts_at", sa.DateTime(timezone=True)),
        sa.Column("minutes_before", sa.Integer()),
        sa.Column("scheduled_at", sa.DateTime(timezone=True)),
        sa.Column("processed_at", sa.DateTime(timezone=True)),
        sa.Column("delivered", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint(
            "workspace_id",
            "event_id",
            "user_id",
            "original_starts_at",
            name="uq_event_reminder_occurrence",
            postgresql_nulls_not_distinct=True,
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "event_id"],
            ["calendar_events.workspace_id", "calendar_events.id"],
            name="fk_event_reminder_event",
        ),
        sa.CheckConstraint("minutes_before BETWEEN 0 AND 10080", name="event_reminder_lead_time"),
        sa.CheckConstraint(
            "NOT delivered OR (scheduled_at IS NOT NULL AND processed_at >= scheduled_at "
            "AND processed_at IS NOT NULL)",
            name="event_reminder_delivery",
        ),
    )
    op.create_index(
        "ix_event_reminders_pending",
        "event_reminders",
        ["scheduled_at"],
        postgresql_where=sa.text("processed_at IS NULL AND scheduled_at IS NOT NULL"),
    )
    op.create_index(
        "ix_event_reminders_delivered",
        "event_reminders",
        ["workspace_id", "user_id", "processed_at", "id"],
        postgresql_where=sa.text("delivered IS TRUE"),
    )
    op.execute("GRANT SELECT, INSERT ON event_reminders TO synapsex_runtime")
    op.execute(
        "GRANT UPDATE (event_id, original_starts_at, minutes_before, "
        "scheduled_at, processed_at, delivered) "
        "ON event_reminders TO synapsex_runtime"
    )


def downgrade() -> None:
    op.drop_table("event_reminders")
