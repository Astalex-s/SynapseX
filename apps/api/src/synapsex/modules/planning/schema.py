from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

from synapsex.identity.schema import metadata

calendar_events = Table(
    "calendar_events",
    metadata,
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("title", Text, nullable=False),
    Column("starts_at", DateTime(timezone=True), nullable=False),
    Column("ends_at", DateTime(timezone=True), nullable=False),
    Column("creation_digest", LargeBinary, nullable=False),
    Column("recurrence", JSONB(none_as_null=True)),
    Column("occurrences_from", DateTime(timezone=True)),
    Column("occurrences_before", DateTime(timezone=True)),
    Column("version", BigInteger, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("char_length(title) BETWEEN 1 AND 200", name="calendar_event_title_length"),
    CheckConstraint("ends_at > starts_at", name="calendar_event_time_order"),
    CheckConstraint("octet_length(creation_digest) = 32", name="calendar_event_digest_length"),
    CheckConstraint("version > 0 AND updated_at >= created_at", name="calendar_event_version_time"),
    Index("ix_calendar_events_workspace_start", "workspace_id", "starts_at", "id"),
)

recurrence_exceptions = Table(
    "recurrence_exceptions",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("event_id", Uuid, primary_key=True),
    Column("original_starts_at", DateTime(timezone=True), primary_key=True),
    Column("title", Text),
    Column("starts_at", DateTime(timezone=True)),
    Column("ends_at", DateTime(timezone=True)),
    ForeignKeyConstraint(
        ["workspace_id", "event_id"],
        ["calendar_events.workspace_id", "calendar_events.id"],
        name="fk_recurrence_exception_event",
    ),
    CheckConstraint(
        "(title IS NULL AND starts_at IS NULL AND ends_at IS NULL) OR "
        "(title IS NOT NULL AND char_length(title) BETWEEN 1 AND 200 "
        "AND starts_at IS NOT NULL AND ends_at IS NOT NULL AND ends_at > starts_at)",
        name="recurrence_exception_replacement",
    ),
    Index("ix_recurrence_exceptions_workspace_start", "workspace_id", "starts_at", "event_id"),
)

inbox_items = Table(
    "inbox_items",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("workspace_id", Uuid, ForeignKey("workspaces.id", ondelete="RESTRICT"), nullable=False),
    Column("created_by", Uuid, ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
    Column("body", Text, nullable=False),
    Column("kind", Text, nullable=False, server_default=text("'text'")),
    Column("version", BigInteger, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("workspace_id", "id", name="uq_inbox_items_workspace_id_id"),
    CheckConstraint("char_length(body) BETWEEN 1 AND 500", name="inbox_body_length"),
    CheckConstraint("kind IN ('text', 'link')", name="inbox_item_kind"),
    CheckConstraint("version > 0", name="inbox_version_positive"),
    CheckConstraint("updated_at >= created_at", name="inbox_timestamp_order"),
)
Index(
    "ix_inbox_items_workspace_created_id",
    inbox_items.c.workspace_id,
    inbox_items.c.created_at.desc(),
    inbox_items.c.id.desc(),
)

inbox_creations = Table(
    "inbox_creations",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("actor_id", Uuid, ForeignKey("users.id", ondelete="RESTRICT"), primary_key=True),
    Column("idempotency_key", Uuid, primary_key=True),
    Column("item_id", Uuid, nullable=False),
    Column("body_digest", LargeBinary, nullable=False),
    Column("response", JSONB, nullable=False),
    CheckConstraint("octet_length(body_digest) = 32", name="inbox_creation_digest_length"),
    ForeignKeyConstraint(
        ["workspace_id", "item_id"],
        ["inbox_items.workspace_id", "inbox_items.id"],
        name="fk_inbox_creation_item",
        deferrable=True,
        initially="DEFERRED",
    ),
)
Index(
    "ix_inbox_creations_workspace_item", inbox_creations.c.workspace_id, inbox_creations.c.item_id
)

tasks = Table(
    "tasks",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), nullable=False),
    Column("source_inbox_id", Uuid, nullable=True),
    Column("source_url", Text, nullable=True),
    Column("source_text", Text, nullable=True),
    Column("title", Text, nullable=False),
    Column("description", Text, nullable=False),
    Column("priority", Text, nullable=False, server_default=text("'normal'")),
    Column("estimate_seconds", Integer, nullable=True),
    Column("status", Text, nullable=False),
    Column("due_date", Date),
    Column("start_date", Date),
    Column("archived_at", DateTime(timezone=True)),
    Column("parent_id", Uuid),
    Column("project_id", Uuid),
    Column("version", BigInteger, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    ForeignKeyConstraint(
        ["workspace_id", "source_inbox_id"],
        ["inbox_items.workspace_id", "inbox_items.id"],
        name="fk_task_source_inbox",
    ),
    UniqueConstraint("workspace_id", "source_inbox_id", name="uq_task_source_inbox"),
    UniqueConstraint("workspace_id", "id", name="uq_tasks_workspace_id_id"),
    ForeignKeyConstraint(
        ["workspace_id", "parent_id"], ["tasks.workspace_id", "tasks.id"], name="fk_task_parent"
    ),
    ForeignKeyConstraint(
        ["workspace_id", "project_id"],
        ["projects.workspace_id", "projects.id"],
        name="fk_task_project",
    ),
    CheckConstraint("parent_id <> id", name="task_not_own_parent"),
    CheckConstraint("char_length(title) BETWEEN 1 AND 200", name="task_title_length"),
    CheckConstraint("status IN ('open', 'completed')", name="task_status"),
    CheckConstraint("priority IN ('low', 'normal', 'high')", name="task_priority"),
    CheckConstraint(
        "estimate_seconds BETWEEN 60 AND 35996400 AND estimate_seconds % 60 = 0",
        name="task_estimate",
    ),
    CheckConstraint("char_length(description) <= 5000", name="task_description_length"),
    CheckConstraint("version > 0 AND updated_at >= created_at", name="task_version_and_time"),
    Index("ix_tasks_workspace_id", "workspace_id", "id"),
    Index("ix_tasks_workspace_due", "workspace_id", "due_date", "id"),
    Index("ix_tasks_workspace_start", "workspace_id", "start_date", "id"),
    Index("ix_tasks_workspace_parent", "workspace_id", "parent_id"),
    Index("ix_tasks_workspace_project", "workspace_id", "project_id"),
    Index("ix_tasks_workspace_archive_created", "workspace_id", "archived_at", "created_at", "id"),
)

task_tags = Table(
    "task_tags",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("task_id", Uuid, primary_key=True),
    Column("tag", Text, primary_key=True),
    ForeignKeyConstraint(
        ["workspace_id", "task_id"], ["tasks.workspace_id", "tasks.id"], name="fk_task_tag_task"
    ),
    CheckConstraint("char_length(tag) BETWEEN 1 AND 32", name="task_tag_length"),
    Index("ix_task_tags_lookup", "workspace_id", "tag", "task_id"),
)

focus_sessions = Table(
    "focus_sessions",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), nullable=False),
    Column("user_id", Uuid, ForeignKey("users.id"), nullable=False),
    Column("task_id", Uuid),
    Column("kind", Text, nullable=False),
    Column("planned_seconds", Integer, nullable=False),
    Column("elapsed_ms", Integer, nullable=False, server_default=text("0")),
    Column("corrected_seconds", Integer),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("active_since", DateTime(timezone=True)),
    Column("ended_at", DateTime(timezone=True)),
    Column("version", BigInteger, nullable=False),
    UniqueConstraint("workspace_id", "user_id", "id", name="uq_focus_person_session"),
    CheckConstraint("corrected_seconds BETWEEN 0 AND 86400", name="focus_corrected_duration"),
    ForeignKeyConstraint(
        ["workspace_id", "task_id"],
        ["tasks.workspace_id", "tasks.id"],
        name="fk_focus_task",
    ),
    CheckConstraint(
        "kind IN ('focus', 'break') AND (kind = 'focus' OR task_id IS NULL)", name="focus_kind"
    ),
    CheckConstraint(
        "planned_seconds BETWEEN 60 AND 10800 AND elapsed_ms BETWEEN 0 AND planned_seconds * 1000",
        name="focus_duration",
    ),
    CheckConstraint(
        "version > 0 AND (ended_at IS NULL "
        "OR (active_since IS NULL AND ended_at >= started_at)) "
        "AND (active_since IS NULL OR active_since >= started_at)",
        name="focus_state",
    ),
)
Index(
    "uq_focus_active_person",
    focus_sessions.c.workspace_id,
    focus_sessions.c.user_id,
    unique=True,
    postgresql_where=focus_sessions.c.ended_at.is_(None),
)
Index(
    "ix_focus_history",
    focus_sessions.c.workspace_id,
    focus_sessions.c.user_id,
    focus_sessions.c.started_at,
    focus_sessions.c.id,
)

focus_corrections = Table(
    "focus_corrections",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("user_id", Uuid, primary_key=True),
    Column("session_id", Uuid, primary_key=True),
    Column("version", BigInteger, primary_key=True),
    Column("previous_ms", BigInteger, nullable=False),
    Column("corrected_seconds", Integer, nullable=False),
    Column("changed_at", DateTime(timezone=True), nullable=False),
    ForeignKeyConstraint(
        ["workspace_id", "user_id", "session_id"],
        ["focus_sessions.workspace_id", "focus_sessions.user_id", "focus_sessions.id"],
        name="fk_focus_correction_session",
    ),
)
