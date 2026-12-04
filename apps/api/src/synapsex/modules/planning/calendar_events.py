from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator
from sqlalchemy import Engine, literal, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import UtcDateTime

from .inbox import IdempotencyConflict, VersionConflict
from .schema import calendar_events


class EventInput(BaseModel):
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


class CalendarEvent(BaseModel):
    id: UUID
    workspace_id: UUID
    title: str
    starts_at: UtcDateTime
    ends_at: UtcDateTime
    version: int


class CalendarEventPage(BaseModel):
    items: list[CalendarEvent]
    next_cursor: UUID | None


class CalendarEventNotFound(Exception):
    pass


class InvalidEventCursor(Exception):
    pass


class CalendarEventService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def create(self, scope: UUID, key: UUID, payload: EventInput) -> CalendarEvent:
        digest = sha256(payload.model_dump_json().encode()).digest()
        now = datetime.now(UTC)
        statement = (
            insert(calendar_events)
            .values(
                **payload.model_dump(),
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
        self, scope: UUID, start: datetime, end: datetime, after: UUID | None, limit: int
    ) -> CalendarEventPage:
        conditions = (
            calendar_events.c.workspace_id == scope,
            calendar_events.c.starts_at < end,
            calendar_events.c.ends_at > start,
        )
        query = select(calendar_events).where(*conditions)
        with self.engine.connect() as connection:
            if after is not None:
                anchor = connection.execute(
                    select(calendar_events.c.starts_at).where(
                        *conditions, calendar_events.c.id == after
                    )
                ).scalar_one_or_none()
                if anchor is None:
                    raise InvalidEventCursor
                query = query.where(
                    tuple_(calendar_events.c.starts_at, calendar_events.c.id)
                    > tuple_(literal(anchor), literal(after))
                )
            rows = (
                connection.execute(
                    query.order_by(calendar_events.c.starts_at, calendar_events.c.id).limit(
                        limit + 1
                    )
                )
                .mappings()
                .all()
            )
        return CalendarEventPage(
            items=[CalendarEvent.model_validate(dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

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
                        **payload.model_dump(),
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
