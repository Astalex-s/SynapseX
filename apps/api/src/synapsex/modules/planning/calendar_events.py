from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated, Self
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator
from sqlalchemy import Engine, literal, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import UtcDateTime

from .calendar_recurrence import EventRecurrence, occurrence_starts
from .inbox import IdempotencyConflict, VersionConflict
from .schema import calendar_events


class EventInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    starts_at: UtcDateTime
    ends_at: UtcDateTime
    recurrence: EventRecurrence | None = None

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
        if self.recurrence and self.recurrence.until:
            local_start = self.starts_at.astimezone(ZoneInfo(self.recurrence.time_zone))
            if self.recurrence.until < local_start.date():
                raise ValueError("Дата завершения повторов должна быть не раньше начала серии")
        return self


class SeriesOccurrence(BaseModel):
    id: UUID
    starts_at: UtcDateTime
    ends_at: UtcDateTime


class CalendarEvent(BaseModel):
    id: UUID
    workspace_id: UUID
    title: str
    starts_at: UtcDateTime
    ends_at: UtcDateTime
    version: int
    recurrence: EventRecurrence | None = None
    series: SeriesOccurrence | None = None


class CalendarEventPage(BaseModel):
    items: list[CalendarEvent]
    next_cursor: str | None


class CalendarEventNotFound(Exception):
    pass


class InvalidEventCursor(Exception):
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


class CalendarEventService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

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
        conditions = (
            calendar_events.c.workspace_id == scope,
            calendar_events.c.starts_at < end,
            or_(calendar_events.c.ends_at > start, calendar_events.c.recurrence.is_not(None)),
        )
        query = select(calendar_events).where(*conditions)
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
                base = CalendarEvent.model_validate(dict(row))
                if base.recurrence is None:
                    if len(items) == limit:
                        return CalendarEventPage(items=items, next_cursor=cursor)
                    items.append(base)
                    cursor = str(base.id)
                    continue
                duration = base.ends_at - base.starts_at
                resume = cursor_time if base.id == cursor_id else None
                source = SeriesOccurrence(
                    id=base.id, starts_at=base.starts_at, ends_at=base.ends_at
                )
                for instant in occurrence_starts(
                    base.recurrence, base.starts_at, duration, start, end, resume
                ):
                    if len(items) == limit:
                        return CalendarEventPage(items=items, next_cursor=cursor)
                    items.append(
                        base.model_copy(
                            update={
                                "id": uuid5(base.id, instant.isoformat()),
                                "starts_at": instant,
                                "ends_at": instant + duration,
                                "series": source,
                            }
                        )
                    )
                    cursor = f"{base.id},{instant.isoformat()}"
        return CalendarEventPage(items=items, next_cursor=None)

    def change(
        self, scope: UUID, event_id: UUID, version: int, payload: EventInput
    ) -> CalendarEvent:
        identity = (calendar_events.c.workspace_id == scope, calendar_events.c.id == event_id)
        with self.engine.begin() as connection:
            row = (
                connection.execute(
                    update(calendar_events)
                    .where(*identity, calendar_events.c.version == version)
                    .values(
                        **event_values(payload),
                        version=calendar_events.c.version + 1,
                        updated_at=datetime.now(UTC),
                    )
                    .returning(calendar_events)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                if (
                    connection.execute(
                        select(calendar_events.c.id).where(*identity)
                    ).scalar_one_or_none()
                    is None
                ):
                    raise CalendarEventNotFound
                raise VersionConflict
            return CalendarEvent.model_validate(dict(row))
