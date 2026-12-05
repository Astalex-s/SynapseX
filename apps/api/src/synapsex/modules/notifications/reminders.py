from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import Connection, Engine, and_, func, literal, select, union_all, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import UtcDateTime
from synapsex.identity.schema import memberships, users
from synapsex.modules.planning.schema import calendar_events, recurrence_exceptions, tasks

from .schema import event_reminders, task_reminders


class ReminderTime(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scheduled_at: UtcDateTime | None


class Notification(BaseModel):
    id: UUID
    task_id: UUID | None
    event_id: UUID | None
    title: str
    scheduled_at: UtcDateTime
    delivered_at: UtcDateTime


class NotificationPage(BaseModel):
    items: list[Notification]
    next_cursor: UUID | None


class ReminderTaskNotFound(Exception):
    pass


class ReminderTaskClosed(Exception):
    pass


class ReminderTimeInPast(Exception):
    pass


class NotificationCursorExpired(Exception):
    pass


reminder = task_reminders.c


class ReminderService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def _current(
        self, connection: Connection, scope: UUID, actor: UUID, task_id: UUID
    ) -> tuple[bool, datetime | None]:
        row = connection.execute(
            select(tasks.c.status, tasks.c.archived_at, reminder.scheduled_at)
            .join_from(
                tasks,
                task_reminders,
                and_(
                    reminder.workspace_id == tasks.c.workspace_id,
                    reminder.task_id == tasks.c.id,
                    reminder.user_id == actor,
                ),
                isouter=True,
            )
            .where(tasks.c.workspace_id == scope, tasks.c.id == task_id)
        ).one_or_none()
        if row is None:
            raise ReminderTaskNotFound
        return row.status == "open" and row.archived_at is None, row.scheduled_at

    def get(self, scope: UUID, actor: UUID, task_id: UUID) -> ReminderTime:
        with self.engine.connect() as connection:
            _, time = self._current(connection, scope, actor, task_id)
        return ReminderTime(scheduled_at=time)

    def schedule(
        self, scope: UUID, actor: UUID, task_id: UUID, time: datetime | None
    ) -> ReminderTime:
        with self.engine.begin() as connection:
            is_open, current = self._current(connection, scope, actor, task_id)
            if time == current:
                return ReminderTime(scheduled_at=current)
            if time is not None:
                if not is_open:
                    raise ReminderTaskClosed
                if time <= connection.execute(select(func.clock_timestamp())).scalar_one():
                    raise ReminderTimeInPast
            statement = insert(task_reminders).values(
                workspace_id=scope,
                user_id=actor,
                task_id=task_id,
                scheduled_at=time,
            )
            # A retry of the same schedule must never reset a delivered notification.
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[reminder.workspace_id, reminder.task_id, reminder.user_id],
                    set_={"scheduled_at": time, "processed_at": None, "delivered": False},
                    where=reminder.scheduled_at.is_distinct_from(time),
                )
            )
        return ReminderTime(scheduled_at=time)

    def deliver(self, batch_size: int = 100) -> int:
        eligible = (
            select(tasks.c.id)
            .join_from(
                tasks,
                memberships,
                memberships.c.workspace_id == tasks.c.workspace_id,
            )
            .join(users, users.c.id == memberships.c.user_id)
            .where(
                tasks.c.workspace_id == reminder.workspace_id,
                tasks.c.id == reminder.task_id,
                memberships.c.user_id == reminder.user_id,
                tasks.c.status == "open",
                tasks.c.archived_at.is_(None),
                users.c.disabled_at.is_(None),
            )
            .correlate(task_reminders)
            .exists()
        )
        due = (
            select(reminder.workspace_id, reminder.task_id, reminder.user_id)
            .where(reminder.processed_at.is_(None), reminder.scheduled_at <= func.now())
            .order_by(reminder.scheduled_at)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
            .cte("due_reminders")
        )
        # Claiming and delivering use one transaction. A crashed transaction leaves the row pending.
        statement = (
            update(task_reminders)
            .where(
                reminder.workspace_id == due.c.workspace_id,
                reminder.task_id == due.c.task_id,
                reminder.user_id == due.c.user_id,
            )
            .values(processed_at=func.now(), delivered=eligible)
        )
        with self.engine.begin() as connection:
            return connection.execute(statement).rowcount + self._deliver_events(
                connection, batch_size
            )

    def _deliver_events(self, connection: Connection, batch_size: int) -> int:
        event = event_reminders.c
        eligible = (
            select(memberships.c.user_id)
            .join_from(
                memberships,
                users,
                users.c.id == memberships.c.user_id,
            )
            .where(
                memberships.c.workspace_id == event.workspace_id,
                memberships.c.user_id == event.user_id,
                users.c.disabled_at.is_(None),
            )
            .correlate(event_reminders)
            .exists()
        )
        due = (
            select(event.id)
            .where(
                event.processed_at.is_(None),
                event.scheduled_at <= func.now(),
            )
            .order_by(event.scheduled_at)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
            .cte("due_events")
        )
        return connection.execute(
            update(event_reminders)
            .where(event.id == due.c.id)
            .values(processed_at=func.now(), delivered=eligible)
        ).rowcount

    def notifications(
        self, scope: UUID, actor: UUID, after: UUID | None, limit: int
    ) -> NotificationPage:
        conditions = (
            reminder.workspace_id == scope,
            reminder.user_id == actor,
            reminder.delivered.is_(True),
        )
        query = (
            select(
                reminder.task_id.label("id"),
                reminder.task_id,
                literal(None).label("event_id"),
                tasks.c.title,
                reminder.scheduled_at,
                reminder.processed_at.label("delivered_at"),
            )
            .join_from(
                task_reminders,
                tasks,
                and_(
                    tasks.c.workspace_id == reminder.workspace_id,
                    tasks.c.id == reminder.task_id,
                ),
            )
            .where(*conditions)
        )
        event = event_reminders.c
        exception = recurrence_exceptions.c
        event_query = (
            select(
                event.id,
                literal(None).label("task_id"),
                event.event_id,
                func.coalesce(exception.title, calendar_events.c.title).label("title"),
                event.scheduled_at,
                event.processed_at.label("delivered_at"),
            )
            .join_from(
                event_reminders,
                calendar_events,
                and_(
                    calendar_events.c.workspace_id == event.workspace_id,
                    calendar_events.c.id == event.event_id,
                ),
            )
            .join_from(
                event_reminders,
                recurrence_exceptions,
                and_(
                    exception.workspace_id == event.workspace_id,
                    exception.event_id == event.event_id,
                    exception.original_starts_at == event.original_starts_at,
                ),
                isouter=True,
            )
            .where(event.workspace_id == scope, event.user_id == actor, event.delivered.is_(True))
        )
        combined = union_all(query, event_query).subquery()
        page = select(combined)
        ordered = combined.c
        with self.engine.connect() as connection:
            if after is not None:
                anchor = connection.execute(
                    select(ordered.delivered_at).where(ordered.id == after)
                ).scalar_one_or_none()
                if anchor is None:
                    raise NotificationCursorExpired
                page = page.where(
                    (ordered.delivered_at < anchor)
                    | and_(ordered.delivered_at == anchor, ordered.id < after)
                )
            rows = (
                connection.execute(
                    page.order_by(ordered.delivered_at.desc(), ordered.id.desc()).limit(limit + 1)
                )
                .mappings()
                .all()
            )
        return NotificationPage(
            items=[Notification.model_validate(dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )
