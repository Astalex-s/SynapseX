from datetime import datetime, timedelta
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import Connection, Engine, and_, func, literal, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import UtcDateTime

from .inbox import IdempotencyConflict, VersionConflict
from .schema import focus_corrections, focus_sessions, tasks

FocusKind = Literal["focus", "break"]
FocusStatus = Literal["running", "paused", "finished"]
FocusAction = Literal["pause", "resume", "finish"]


class FocusStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: FocusKind
    minutes: Annotated[int, Field(strict=True, ge=1, le=180)]
    task_id: UUID | None = None

    @model_validator(mode="after")
    def only_focus_has_task(self) -> Self:
        if self.kind == "break" and self.task_id is not None:
            raise ValueError("Перерыв не привязывается к задаче")
        return self


class FocusCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: FocusAction


class FocusSession(BaseModel):
    id: UUID
    task_id: UUID | None
    task_title: str | None
    kind: FocusKind
    status: FocusStatus
    planned_seconds: int
    elapsed_ms: int
    corrected_seconds: int | None = None
    started_at: UtcDateTime
    ended_at: UtcDateTime | None
    version: int


class FocusHistory(BaseModel):
    items: list[FocusSession]
    next_cursor: UUID | None


class FocusCorrectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seconds: Annotated[int, Field(strict=True, ge=0, le=86_400)]


class FocusCorrection(BaseModel):
    version: int
    previous_ms: int
    corrected_seconds: int
    changed_at: UtcDateTime


class FocusCorrectionPage(BaseModel):
    items: list[FocusCorrection]
    next_cursor: int | None


class FocusClock(BaseModel):
    planned_seconds: int
    elapsed_ms: int
    started_at: UtcDateTime
    active_since: UtcDateTime | None
    ended_at: UtcDateTime | None

    def elapsed_at(self, now: datetime) -> int:
        if self.active_since is None:
            return self.elapsed_ms
        interval = max(timedelta(0), now - self.active_since)
        return min(
            self.planned_seconds * 1000, self.elapsed_ms + interval // timedelta(milliseconds=1)
        )

    def end_at(self, now: datetime) -> datetime | None:
        if self.ended_at is not None or self.active_since is None:
            return self.ended_at
        deadline = self.active_since + timedelta(
            milliseconds=self.planned_seconds * 1000 - self.elapsed_ms
        )
        return deadline if now >= deadline else None


class FocusSessionNotFound(Exception):
    pass


class FocusTaskNotFound(Exception):
    pass


class InvalidFocusTransition(Exception):
    pass


class InvalidFocusCursor(Exception):
    pass


focus = focus_sessions.c
correction = focus_corrections.c
session_query = select(focus_sessions, tasks.c.title.label("task_title")).join_from(
    focus_sessions,
    tasks,
    and_(tasks.c.workspace_id == focus.workspace_id, tasks.c.id == focus.task_id),
    isouter=True,
)


def snapshot(row: dict[str, object], now: datetime) -> FocusSession:
    clock = FocusClock.model_validate(row)
    ended = clock.end_at(now)
    status: FocusStatus = (
        "finished" if ended is not None else "paused" if clock.active_since is None else "running"
    )
    return FocusSession.model_validate(
        {
            **row,
            "status": status,
            "ended_at": ended,
            "elapsed_ms": clock.elapsed_at(now),
        }
    )


def database_now(connection: Connection) -> datetime:
    value: datetime = connection.execute(select(func.clock_timestamp())).scalar_one()
    return value


class FocusService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def get(self, scope: UUID, actor: UUID, session_id: UUID) -> FocusSession:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    session_query.where(
                        focus.workspace_id == scope,
                        focus.user_id == actor,
                        focus.id == session_id,
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise FocusSessionNotFound
            return snapshot(dict(row), database_now(connection))

    def latest(self, scope: UUID, actor: UUID) -> FocusSession | None:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    session_query.where(focus.workspace_id == scope, focus.user_id == actor)
                    .order_by(
                        focus.ended_at.is_(None).desc(), focus.started_at.desc(), focus.id.desc()
                    )
                    .limit(1)
                )
                .mappings()
                .one_or_none()
            )
            return snapshot(dict(row), database_now(connection)) if row is not None else None

    def history(self, scope: UUID, actor: UUID, after: UUID | None, limit: int) -> FocusHistory:
        with self.engine.connect() as connection:
            now = database_now(connection)
            # A timer can expire with the browser closed and before any write finalizes its row.
            finished = or_(
                focus.ended_at.is_not(None),
                focus.active_since
                + (focus.planned_seconds * 1000 - focus.elapsed_ms)
                * literal(timedelta(milliseconds=1))
                <= now,
            )
            query = session_query.where(
                focus.workspace_id == scope, focus.user_id == actor, finished
            )
            if after is not None:
                anchor = connection.execute(
                    select(focus.started_at).where(
                        focus.workspace_id == scope,
                        focus.user_id == actor,
                        focus.id == after,
                        finished,
                    )
                ).scalar_one_or_none()
                if anchor is None:
                    raise InvalidFocusCursor
                query = query.where(
                    tuple_(focus.started_at, focus.id) < tuple_(literal(anchor), literal(after))
                )
            rows = (
                connection.execute(
                    query.order_by(focus.started_at.desc(), focus.id.desc()).limit(limit + 1)
                )
                .mappings()
                .all()
            )
            return FocusHistory(
                items=[snapshot(dict(row), now) for row in rows[:limit]],
                next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
            )

    def corrections(
        self,
        scope: UUID,
        actor: UUID,
        session_id: UUID,
        after: int | None,
        limit: int,
    ) -> FocusCorrectionPage:
        with self.engine.connect() as connection:
            exists = connection.execute(
                select(focus.id).where(
                    focus.workspace_id == scope,
                    focus.user_id == actor,
                    focus.id == session_id,
                )
            ).scalar_one_or_none()
            if exists is None:
                raise FocusSessionNotFound
            query = select(focus_corrections).where(
                correction.workspace_id == scope,
                correction.user_id == actor,
                correction.session_id == session_id,
            )
            if after is not None:
                query = query.where(correction.version < after)
            rows = (
                connection.execute(query.order_by(correction.version.desc()).limit(limit + 1))
                .mappings()
                .all()
            )
            return FocusCorrectionPage(
                items=[FocusCorrection.model_validate(dict(row)) for row in rows[:limit]],
                next_cursor=rows[limit - 1]["version"] if len(rows) > limit else None,
            )

    def correct(
        self,
        scope: UUID,
        actor: UUID,
        session_id: UUID,
        version: int,
        seconds: int,
    ) -> FocusSession:
        owned = (focus.workspace_id == scope, focus.user_id == actor, focus.id == session_id)
        with self.engine.begin() as connection:
            row = (
                connection.execute(session_query.where(*owned).with_for_update(of=focus_sessions))
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise FocusSessionNotFound
            now = database_now(connection)
            current = snapshot(dict(row), now)
            if current.version != version:
                # The next version with this correction is a retry of an already saved value.
                if current.version == version + 1 and current.corrected_seconds == seconds:
                    return current
                raise VersionConflict
            if current.ended_at is None:
                raise InvalidFocusTransition
            previous = (
                current.elapsed_ms
                if current.corrected_seconds is None
                else current.corrected_seconds * 1000
            )
            if previous == seconds * 1000:
                return current
            # Closing a naturally expired row here preserves the measured time and avoids
            # a later start re-finalizing this corrected session.
            changed = (
                connection.execute(
                    update(focus_sessions)
                    .where(*owned)
                    .values(
                        active_since=None,
                        ended_at=current.ended_at,
                        elapsed_ms=current.elapsed_ms,
                        corrected_seconds=seconds,
                        version=focus.version + 1,
                    )
                    .returning(focus_sessions)
                )
                .mappings()
                .one()
            )
            connection.execute(
                insert(focus_corrections).values(
                    workspace_id=scope,
                    user_id=actor,
                    session_id=session_id,
                    version=changed["version"],
                    previous_ms=previous,
                    corrected_seconds=seconds,
                    changed_at=now,
                )
            )
            return snapshot({**changed, "task_title": current.task_title}, now)

    def start(self, scope: UUID, actor: UUID, key: UUID, payload: FocusStart) -> FocusSession:
        owned = (focus.workspace_id == scope, focus.user_id == actor)
        with self.engine.begin() as connection:
            # Starts must serialize even before the first session row exists.
            connection.execute(
                select(
                    func.pg_advisory_xact_lock(
                        func.hashtextextended(f"synapsex:focus:{scope}:{actor}", 0)
                    )
                )
            )
            replay = (
                connection.execute(session_query.where(*owned, focus.id == key))
                .mappings()
                .one_or_none()
            )
            now = database_now(connection)
            if replay is not None:
                if (replay["kind"], replay["task_id"], replay["planned_seconds"]) != (
                    payload.kind,
                    payload.task_id,
                    payload.minutes * 60,
                ):
                    raise IdempotencyConflict
                return snapshot(dict(replay), now)
            active = (
                connection.execute(
                    select(focus_sessions).where(*owned, focus.ended_at.is_(None)).with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            now = database_now(connection)
            if active is not None:
                clock = FocusClock.model_validate(dict(active))
                deadline = clock.end_at(now)
                if deadline is None:
                    raise InvalidFocusTransition
                connection.execute(
                    update(focus_sessions)
                    .where(focus.id == active["id"])
                    .values(
                        ended_at=deadline,
                        active_since=None,
                        elapsed_ms=clock.planned_seconds * 1000,
                        version=focus.version + 1,
                    )
                )
            title = None
            if payload.task_id is not None:
                title = connection.execute(
                    select(tasks.c.title).where(
                        tasks.c.workspace_id == scope,
                        tasks.c.id == payload.task_id,
                        tasks.c.archived_at.is_(None),
                        tasks.c.status == "open",
                    )
                ).scalar_one_or_none()
                if title is None:
                    raise FocusTaskNotFound
            created = (
                connection.execute(
                    insert(focus_sessions)
                    .values(
                        id=key,
                        workspace_id=scope,
                        user_id=actor,
                        task_id=payload.task_id,
                        kind=payload.kind,
                        planned_seconds=payload.minutes * 60,
                        started_at=now,
                        active_since=now,
                        version=1,
                    )
                    .on_conflict_do_nothing(index_elements=[focus.id])
                    .returning(focus_sessions)
                )
                .mappings()
                .one_or_none()
            )
            if created is None:
                raise IdempotencyConflict
            return snapshot({**created, "task_title": title}, now)

    def change(
        self,
        scope: UUID,
        actor: UUID,
        session_id: UUID,
        version: int,
        action: FocusAction,
    ) -> FocusSession:
        owned = (focus.workspace_id == scope, focus.user_id == actor, focus.id == session_id)
        with self.engine.begin() as connection:
            row = (
                connection.execute(session_query.where(*owned).with_for_update(of=focus_sessions))
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise FocusSessionNotFound
            if row["version"] != version:
                raise VersionConflict
            now = database_now(connection)
            current = snapshot(dict(row), now)
            if current.status == "finished":
                return current
            if (action == "pause" and current.status != "running") or (
                action == "resume" and current.status != "paused"
            ):
                raise InvalidFocusTransition
            changed = (
                connection.execute(
                    update(focus_sessions)
                    .where(*owned)
                    .values(
                        active_since=now if action == "resume" else None,
                        ended_at=now if action == "finish" else None,
                        elapsed_ms=current.elapsed_ms,
                        version=focus.version + 1,
                    )
                    .returning(focus_sessions)
                )
                .mappings()
                .one()
            )
            return snapshot({**changed, "task_title": current.task_title}, now)
