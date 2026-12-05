from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Table,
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
