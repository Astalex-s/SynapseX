from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Table,
    UniqueConstraint,
    Uuid,
    false,
)

from synapsex.identity.schema import metadata

task_reminders = Table(
    "task_reminders",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("task_id", Uuid, primary_key=True),
    Column("user_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("scheduled_at", DateTime(timezone=True)),
    Column("processed_at", DateTime(timezone=True)),
    Column("delivered", Boolean, nullable=False, server_default=false()),
    ForeignKeyConstraint(
        ["workspace_id", "task_id"],
        ["tasks.workspace_id", "tasks.id"],
        name="fk_task_reminder_task",
    ),
    CheckConstraint(
        "NOT delivered OR (scheduled_at IS NOT NULL AND processed_at >= scheduled_at "
        "AND processed_at IS NOT NULL)",
        name="task_reminder_delivery",
    ),
)
Index(
    "ix_task_reminders_pending",
    task_reminders.c.scheduled_at,
    postgresql_where=task_reminders.c.processed_at.is_(None)
    & task_reminders.c.scheduled_at.is_not(None),
)
Index(
    "ix_task_reminders_delivered",
    task_reminders.c.workspace_id,
    task_reminders.c.user_id,
    task_reminders.c.processed_at,
    task_reminders.c.task_id,
    postgresql_where=task_reminders.c.delivered.is_(True),
)

event_reminders = Table(
    "event_reminders",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("workspace_id", Uuid, nullable=False),
    Column("event_id", Uuid, nullable=False),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("original_starts_at", DateTime(timezone=True)),
    Column("minutes_before", Integer),
    Column("scheduled_at", DateTime(timezone=True)),
    Column("processed_at", DateTime(timezone=True)),
    Column("delivered", Boolean, nullable=False, server_default=false()),
    UniqueConstraint(
        "workspace_id",
        "event_id",
        "user_id",
        "original_starts_at",
        name="uq_event_reminder_occurrence",
        postgresql_nulls_not_distinct=True,
    ),
    ForeignKeyConstraint(
        ["workspace_id", "event_id"],
        ["calendar_events.workspace_id", "calendar_events.id"],
        name="fk_event_reminder_event",
    ),
    CheckConstraint("minutes_before BETWEEN 0 AND 10080", name="event_reminder_lead_time"),
    CheckConstraint(
        "NOT delivered OR (scheduled_at IS NOT NULL AND processed_at >= scheduled_at "
        "AND processed_at IS NOT NULL)",
        name="event_reminder_delivery",
    ),
)
Index(
    "ix_event_reminders_pending",
    event_reminders.c.scheduled_at,
    postgresql_where=event_reminders.c.processed_at.is_(None)
    & event_reminders.c.scheduled_at.is_not(None),
)
Index(
    "ix_event_reminders_delivered",
    event_reminders.c.workspace_id,
    event_reminders.c.user_id,
    event_reminders.c.processed_at,
    event_reminders.c.id,
    postgresql_where=event_reminders.c.delivered.is_(True),
)
