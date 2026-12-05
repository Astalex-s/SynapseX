from collections.abc import Iterator
from datetime import UTC, datetime, time, timedelta
from hashlib import sha256
from heapq import merge
from typing import Annotated, Self
from uuid import UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)
from sqlalchemy import Connection, Engine, and_, case, func, literal, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import UtcDateTime
from synapsex.modules.notifications.schema import event_reminders

from .calendar_recurrence import (
    EventRecurrence,
    matches_occurrence,
    occurrence_on,
    occurrence_starts,
    recurrence_step,
)
from .inbox import IdempotencyConflict, VersionConflict
from .schema import calendar_events, recurrence_exceptions


class EventDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    starts_at: UtcDateTime
    ends_at: UtcDateTime

    @field_validator("title")
    @classmethod
    def reject_null(cls, title: str) -> str:
        if "\x00" in title:
            raise ValueError("Название содержит недопустимый символ")
        return title

    @model_validator(mode="after")
    def validate_order(self) -> Self:
        if self.ends_at <= self.starts_at:
            raise ValueError("Окончание должно быть позже начала")
        return self


class EventInput(EventDetails):
    recurrence: EventRecurrence | None = None

    @model_validator(mode="after")
    def validate_until(self) -> Self:
        if self.recurrence and self.recurrence.until:
            local_start = self.starts_at.astimezone(ZoneInfo(self.recurrence.time_zone))
            if self.recurrence.until < local_start.date():
                raise ValueError("Дата завершения повторов должна быть не раньше начала серии")
        return self


class SeriesOccurrence(BaseModel):
    id: UUID
    title: str
    starts_at: UtcDateTime
    ends_at: UtcDateTime
    original_starts_at: UtcDateTime


class OccurrenceChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    original_starts_at: UtcDateTime
    replacement: EventDetails | None


class FutureOccurrencesChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    original_starts_at: UtcDateTime
    replacement: EventInput


class EventReminder(BaseModel):
    model_config = ConfigDict(extra="forbid")
    minutes_before: Annotated[int, Field(strict=True, ge=0, le=10080)] | None


event_overrides = TypeAdapter(list[OccurrenceChange])


class CalendarEvent(BaseModel):
    id: UUID
    workspace_id: UUID
    title: str
    starts_at: UtcDateTime
    ends_at: UtcDateTime
    version: int
    recurrence: EventRecurrence | None = None
    series: SeriesOccurrence | None = None


class StoredCalendarEvent(CalendarEvent):
    occurrences_from: UtcDateTime | None = None
    occurrences_before: UtcDateTime | None = None


class CalendarEventPage(BaseModel):
    items: list[CalendarEvent]
    next_cursor: str | None


class CalendarEventNotFound(Exception):
    pass


class InvalidEventCursor(Exception):
    pass


class CalendarOccurrenceNotFound(Exception):
    pass


class InvalidSeriesBoundary(Exception):
    pass


class EventReminderTimeInPast(Exception):
    pass


def event_values(payload: EventInput) -> dict[str, object]:
    values = payload.model_dump(exclude={"recurrence"})
    values["recurrence"] = (
        payload.recurrence.model_dump(mode="json") if payload.recurrence else None
    )
    return values


def decode_event_cursor(after: str) -> tuple[UUID, datetime | None]:
    event_id, _, raw_time = after.partition(",")
    try:
        instance = datetime.fromisoformat(raw_time) if raw_time else None
        if instance is not None and instance.utcoffset() is None:
            raise ValueError("Occurrence cursor must contain a UTC offset")
        return UUID(event_id), instance.astimezone(UTC) if instance is not None else None
    except (ValueError, OverflowError) as error:
        raise InvalidEventCursor from error


def write_event(
    connection: Connection, scope: UUID, event_id: UUID, version: int, values: dict[str, object]
) -> StoredCalendarEvent:
    identity = (calendar_events.c.workspace_id == scope, calendar_events.c.id == event_id)
    row = (
        connection.execute(
            update(calendar_events)
            .where(*identity, calendar_events.c.version == version)
            .values(**values, version=calendar_events.c.version + 1, updated_at=datetime.now(UTC))
            .returning(calendar_events)
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        if (
            connection.execute(select(calendar_events.c.id).where(*identity)).scalar_one_or_none()
            is None
        ):
            raise CalendarEventNotFound
        raise VersionConflict
    return StoredCalendarEvent.model_validate(dict(row))


def require_occurrence(base: StoredCalendarEvent, instant: datetime) -> EventRecurrence:
    rule = base.recurrence
    if (
        rule is None
        or (base.occurrences_before is not None and instant >= base.occurrences_before)
        or not matches_occurrence(rule, base.starts_at, instant)
    ):
        raise CalendarOccurrenceNotFound
    return rule


def effective_start(
    connection: Connection, base: StoredCalendarEvent, original: datetime | None
) -> datetime | None:
    if original is None:
        return base.starts_at if base.recurrence is None else None
    require_occurrence(base, original)
    exception = recurrence_exceptions.c
    row = connection.execute(
        select(exception.starts_at).where(
            exception.workspace_id == base.workspace_id,
            exception.event_id == base.id,
            exception.original_starts_at == original,
        )
    ).one_or_none()
    return original if row is None else row.starts_at


def refresh_event_reminders(
    connection: Connection, base: StoredCalendarEvent, *, original: datetime | None = None
) -> None:
    reminder = event_reminders.c
    exceptions = recurrence_exceptions.c
    query = (
        select(
            event_reminders,
            exceptions.original_starts_at.label("exception_key"),
            exceptions.starts_at.label("exception_start"),
        )
        .join_from(
            event_reminders,
            recurrence_exceptions,
            and_(
                exceptions.workspace_id == reminder.workspace_id,
                exceptions.event_id == reminder.event_id,
                exceptions.original_starts_at == reminder.original_starts_at,
            ),
            isouter=True,
        )
        .where(
            reminder.workspace_id == base.workspace_id,
            reminder.event_id == base.id,
            reminder.minutes_before.is_not(None),
            reminder.processed_at.is_(None),
        )
    )
    if original is not None:
        query = query.where(reminder.original_starts_at == original)
    now = datetime.now(UTC)
    for row in connection.execute(query.with_for_update(of=event_reminders)).mappings():
        slot = row["original_starts_at"]
        if slot is None:
            starts_at = base.starts_at if base.recurrence is None else None
        else:
            try:
                require_occurrence(base, slot)
            except CalendarOccurrenceNotFound:
                starts_at = None
            else:
                starts_at = row["exception_start"] if row["exception_key"] else slot
        due_at = (
            starts_at - timedelta(minutes=row["minutes_before"])
            if starts_at is not None and starts_at >= now
            else None
        )
        connection.execute(
            update(event_reminders).where(reminder.id == row["id"]).values(scheduled_at=due_at)
        )


def expand_series(
    base: StoredCalendarEvent,
    overrides: list[OccurrenceChange],
    start: datetime,
    end: datetime,
    after: datetime | None,
) -> Iterator[tuple[datetime, CalendarEvent]]:
    rule = base.recurrence
    if rule is None:
        return
    cutoff = base.occurrences_before
    duration = base.ends_at - base.starts_at
    altered = {override.original_starts_at: override.replacement for override in overrides}
    original = (
        (instant, None)
        for instant in occurrence_starts(
            rule, base.starts_at, duration, start, min(end, cutoff) if cutoff else end, after
        )
        if instant not in altered
    )
    moved = (
        (instant, replacement)
        for instant, replacement in sorted(altered.items())
        if replacement is not None
        and replacement.starts_at < end
        and replacement.ends_at > start
        and (after is None or instant > after)
        and (cutoff is None or instant < cutoff)
        # A redefined series can leave an override whose original date is no longer scheduled.
        and matches_occurrence(rule, base.starts_at, instant)
    )
    for instant, replacement in merge(original, moved, key=lambda item: item[0]):
        source = SeriesOccurrence(
            id=base.id,
            title=base.title,
            starts_at=base.starts_at,
            ends_at=base.ends_at,
            original_starts_at=instant,
        )
        # Cursor and identity follow the original slot, even when its visible date changes.
        fields = (
            replacement.model_dump()
            if replacement is not None
            else {"starts_at": instant, "ends_at": instant + duration}
        )
        yield (
            instant,
            base.model_copy(
                update={**fields, "id": uuid5(base.id, instant.isoformat()), "series": source}
            ),
        )


class CalendarEventService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def reminder(
        self,
        scope: UUID,
        actor: UUID,
        event_id: UUID,
        original: datetime | None,
        change: EventReminder | None = None,
    ) -> EventReminder:
        table = calendar_events.c
        reminder = event_reminders.c
        identity = (
            reminder.workspace_id == scope,
            reminder.event_id == event_id,
            reminder.user_id == actor,
            reminder.original_starts_at.is_not_distinct_from(original),
        )
        with self.engine.begin() as connection:
            query = select(calendar_events).where(table.workspace_id == scope, table.id == event_id)
            # Event writes take this lock first, so a schedule cannot use a stale event start.
            if change is not None:
                query = query.with_for_update()
            row = connection.execute(query).mappings().one_or_none()
            if row is None:
                raise CalendarEventNotFound
            start = effective_start(
                connection, StoredCalendarEvent.model_validate(dict(row)), original
            )
            if start is None:
                raise CalendarOccurrenceNotFound
            current = connection.execute(
                select(reminder.minutes_before).where(*identity)
            ).scalar_one_or_none()
            if change is None or change.minutes_before == current:
                return EventReminder(minutes_before=current)
            minutes = change.minutes_before
            scheduled = start - timedelta(minutes=minutes) if minutes is not None else None
            if (
                scheduled is not None
                and scheduled <= connection.execute(select(func.clock_timestamp())).scalar_one()
            ):
                raise EventReminderTimeInPast
            statement = insert(event_reminders).values(
                id=uuid4(),
                workspace_id=scope,
                event_id=event_id,
                user_id=actor,
                original_starts_at=original,
                minutes_before=minutes,
                scheduled_at=scheduled,
            )
            connection.execute(
                statement.on_conflict_do_update(
                    constraint="uq_event_reminder_occurrence",
                    set_={
                        "minutes_before": minutes,
                        "scheduled_at": scheduled,
                        "delivered": False,
                        "processed_at": None,
                    },
                )
            )
            return change

    def create(self, scope: UUID, key: UUID, payload: EventInput) -> CalendarEvent:
        # Excluding null recurrence keeps replay keys valid for events created before this field.
        digest = sha256(payload.model_dump_json(exclude_none=True).encode()).digest()
        now = datetime.now(UTC)
        statement = (
            insert(calendar_events)
            .values(
                **event_values(payload),
                workspace_id=scope,
                id=key,
                creation_digest=digest,
                version=1,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["workspace_id", "id"])
            .returning(calendar_events)
        )
        with self.engine.begin() as connection:
            row = connection.execute(statement).mappings().one_or_none()
            if row is None:
                # The original digest survives edits, so retries cannot recreate or revert an event.
                row = (
                    connection.execute(
                        select(calendar_events).where(
                            calendar_events.c.workspace_id == scope, calendar_events.c.id == key
                        )
                    )
                    .mappings()
                    .one()
                )
                if row["creation_digest"] != digest:
                    raise IdempotencyConflict
            return CalendarEvent.model_validate(dict(row))

    def list_period(
        self, scope: UUID, start: datetime, end: datetime, after: str | None, limit: int
    ) -> CalendarEventPage:
        exceptions = recurrence_exceptions.c
        event = calendar_events.c
        related = (exceptions.workspace_id == event.workspace_id, exceptions.event_id == event.id)
        moved_overlap = and_(exceptions.starts_at < end, exceptions.ends_at > start)
        has_move_in_period = select(exceptions.event_id).where(*related, moved_overlap).exists()
        conditions = (
            calendar_events.c.workspace_id == scope,
            or_(
                and_(
                    event.starts_at < end, or_(event.ends_at > start, event.recurrence.is_not(None))
                ),
                and_(event.recurrence.is_not(None), has_move_in_period),
            ),
        )
        original_overlap = and_(
            exceptions.original_starts_at < end,
            exceptions.original_starts_at + (event.ends_at - event.starts_at) > start,
        )
        replacement = case(
            (
                exceptions.starts_at.is_not(None),
                func.jsonb_build_object(
                    "title",
                    exceptions.title,
                    "starts_at",
                    exceptions.starts_at,
                    "ends_at",
                    exceptions.ends_at,
                ),
            )
        )
        overrides = (
            select(
                func.jsonb_agg(
                    func.jsonb_build_object(
                        "original_starts_at",
                        exceptions.original_starts_at,
                        "replacement",
                        replacement,
                    )
                )
            )
            .where(*related, or_(original_overlap, moved_overlap))
            .scalar_subquery()
        )
        # Read relevant exceptions with the source rows in the same SQL snapshot.
        query = select(calendar_events, overrides.label("overrides")).where(*conditions)
        cursor_id, cursor_time = decode_event_cursor(after) if after is not None else (None, None)
        items: list[CalendarEvent] = []
        cursor: str | None = None
        with self.engine.connect() as connection:
            if cursor_id is not None:
                anchor = connection.execute(
                    select(calendar_events.c.starts_at, calendar_events.c.recurrence).where(
                        *conditions, calendar_events.c.id == cursor_id
                    )
                ).one_or_none()
                if anchor is None or (cursor_time is not None and anchor.recurrence is None):
                    raise InvalidEventCursor
                position = tuple_(calendar_events.c.starts_at, calendar_events.c.id)
                marker = tuple_(literal(anchor.starts_at), literal(cursor_id))
                query = query.where(
                    position >= marker if cursor_time is not None else position > marker
                )
            # A page may end halfway through a series. Stream source rows and resume from
            # the last emitted occurrence without generating or storing unused instances.
            rows = (
                connection.execution_options(yield_per=limit)
                .execute(query.order_by(calendar_events.c.starts_at, calendar_events.c.id))
                .mappings()
            )
            for row in rows:
                base = StoredCalendarEvent.model_validate(dict(row))
                if base.recurrence is None:
                    if (
                        base.occurrences_before is not None
                        and base.starts_at >= base.occurrences_before
                    ):
                        continue
                    if len(items) == limit:
                        return CalendarEventPage(items=items, next_cursor=cursor)
                    items.append(base)
                    cursor = str(base.id)
                    continue
                resume = cursor_time if base.id == cursor_id else None
                for instant, occurrence in expand_series(
                    base,
                    event_overrides.validate_python(row["overrides"] or []),
                    start,
                    end,
                    resume,
                ):
                    if len(items) == limit:
                        return CalendarEventPage(items=items, next_cursor=cursor)
                    items.append(occurrence)
                    cursor = f"{base.id},{instant.isoformat()}"
        return CalendarEventPage(items=items, next_cursor=None)

    def change(
        self, scope: UUID, event_id: UUID, version: int, payload: EventInput
    ) -> CalendarEvent:
        with self.engine.begin() as connection:
            changed = write_event(connection, scope, event_id, version, event_values(payload))
            if (
                changed.occurrences_from is not None
                and changed.starts_at < changed.occurrences_from
            ) or (
                changed.occurrences_before is not None
                and changed.starts_at >= changed.occurrences_before
            ):
                raise InvalidSeriesBoundary
            refresh_event_reminders(connection, changed)
            return changed

    def change_occurrence(
        self, scope: UUID, event_id: UUID, version: int, payload: OccurrenceChange
    ) -> CalendarEvent:
        with self.engine.begin() as connection:
            # Use the same version lock as series edits. Invalid overrides roll back the bump.
            base = write_event(connection, scope, event_id, version, {})
            require_occurrence(base, payload.original_starts_at)
            replacement = (
                payload.replacement.model_dump()
                if payload.replacement is not None
                else {"title": None, "starts_at": None, "ends_at": None}
            )
            statement = insert(recurrence_exceptions).values(
                workspace_id=scope,
                event_id=event_id,
                original_starts_at=payload.original_starts_at,
                **replacement,
            )
            connection.execute(
                statement.on_conflict_do_update(
                    index_elements=["workspace_id", "event_id", "original_starts_at"],
                    set_=replacement,
                )
            )
            refresh_event_reminders(connection, base, original=payload.original_starts_at)
            return base

    def change_future(
        self, scope: UUID, event_id: UUID, version: int, payload: FutureOccurrencesChange
    ) -> CalendarEvent:
        split = payload.original_starts_at
        replacement = payload.replacement
        next_id = uuid5(event_id, f"split:{split.isoformat()}")
        table = calendar_events.c
        with self.engine.begin() as connection:
            row = (
                connection.execute(
                    select(calendar_events)
                    .where(table.workspace_id == scope, table.id == event_id)
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise CalendarEventNotFound
            base = StoredCalendarEvent.model_validate(dict(row))
            if base.version != version:
                raise VersionConflict
            rule = require_occurrence(base, split)
            zone = ZoneInfo(rule.time_zone)
            split_day = split.astimezone(zone).date()
            next_rule = replacement.recurrence
            if (
                replacement.starts_at.astimezone(zone).date() < split_day
                or (next_rule is not None and next_rule.time_zone != rule.time_zone)
                or (
                    base.occurrences_before is not None
                    and replacement.starts_at >= base.occurrences_before
                )
            ):
                raise InvalidSeriesBoundary
            # Cut at the start of the selected local day so later edits to the old segment
            # cannot reintroduce a repeat at a different hour on the split day.
            boundary = datetime.combine(split_day, time.min, zone).astimezone(UTC)
            previous = write_event(
                connection, scope, event_id, version, {"occurrences_before": boundary}
            )
            now = datetime.now(UTC)
            created = (
                connection.execute(
                    insert(calendar_events)
                    .values(
                        **event_values(replacement),
                        workspace_id=scope,
                        id=next_id,
                        version=1,
                        created_at=now,
                        updated_at=now,
                        occurrences_from=boundary,
                        occurrences_before=base.occurrences_before,
                        creation_digest=sha256(payload.model_dump_json().encode()).digest(),
                    )
                    .on_conflict_do_nothing(index_elements=["workspace_id", "id"])
                    .returning(calendar_events)
                )
                .mappings()
                .one_or_none()
            )
            if created is None:
                raise VersionConflict

            if next_rule is not None:
                copy_future_exceptions(
                    connection, base, rule, split, replacement, next_rule, next_id
                )
            upcoming = StoredCalendarEvent.model_validate(dict(created))
            reminders = event_reminders.c
            pending = connection.execute(
                select(reminders.id, reminders.original_starts_at)
                .where(
                    reminders.workspace_id == scope,
                    reminders.event_id == event_id,
                    reminders.original_starts_at >= split,
                    reminders.processed_at.is_(None),
                    reminders.minutes_before.is_not(None),
                )
                .with_for_update()
            ).all()
            for pending_reminder in pending:
                original = pending_reminder.original_starts_at
                if base.occurrences_before is not None and original >= base.occurrences_before:
                    continue
                if not matches_occurrence(rule, base.starts_at, original):
                    continue
                if next_rule is None and original != split:
                    continue
                mapped = (
                    remap_slot(rule, split, replacement, next_rule, original) if next_rule else None
                )
                if next_rule is not None and mapped is None:
                    continue
                if (
                    mapped is not None
                    and base.occurrences_before is not None
                    and mapped >= base.occurrences_before
                ):
                    continue
                connection.execute(
                    update(event_reminders)
                    .where(reminders.id == pending_reminder.id)
                    .values(
                        event_id=next_id,
                        original_starts_at=mapped,
                    )
                )
            refresh_event_reminders(connection, previous)
            refresh_event_reminders(connection, upcoming)
            return upcoming


def copy_future_exceptions(
    connection: Connection,
    base: StoredCalendarEvent,
    rule: EventRecurrence,
    split: datetime,
    replacement: EventInput,
    next_rule: EventRecurrence,
    next_id: UUID,
) -> None:
    exceptions = recurrence_exceptions.c
    rows = connection.execute(
        select(recurrence_exceptions).where(
            exceptions.workspace_id == base.workspace_id,
            exceptions.event_id == base.id,
            exceptions.original_starts_at > split,
        )
    ).mappings()
    overrides = []
    for row in rows:
        original = row["original_starts_at"]
        if (
            base.occurrences_before is not None and original >= base.occurrences_before
        ) or not matches_occurrence(rule, base.starts_at, original):
            continue
        instant = remap_slot(rule, split, replacement, next_rule, original)
        if instant is None or (
            base.occurrences_before is not None and instant >= base.occurrences_before
        ):
            continue
        overrides.append({**row, "event_id": next_id, "original_starts_at": instant})
    if overrides:
        connection.execute(insert(recurrence_exceptions), overrides)


def remap_slot(
    rule: EventRecurrence,
    split: datetime,
    replacement: EventInput,
    next_rule: EventRecurrence,
    original: datetime,
) -> datetime | None:
    # Use the same slot mapping for exceptions and their reminders across DST changes.
    zone = ZoneInfo(rule.time_zone)
    split_day = split.astimezone(zone).date()
    local_first = replacement.starts_at.astimezone(zone)
    index = (original.astimezone(zone).date() - split_day).days // recurrence_step(rule)
    offset = index * recurrence_step(next_rule)
    if offset > ((next_rule.until or datetime.max.date()) - local_first.date()).days:
        return None
    day = local_first.date() + timedelta(days=offset)
    return occurrence_on(replacement.starts_at, local_first, day, zone)
