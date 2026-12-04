from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import Engine, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import UtcDateTime

from .inbox import InboxNotFound, VersionConflict
from .schema import inbox_items, tasks

TaskStatus = Literal["open", "completed"]
TaskPriority = Literal["low", "normal", "high"]


class TaskDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    description: str = Field(max_length=5000)
    priority: TaskPriority
    estimate_seconds: int | None = Field(ge=60, le=35_996_400, multiple_of=60)

    @field_validator("title", "description")
    @classmethod
    def reject_null(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Text cannot contain a null character")
        return value


class Task(BaseModel):
    id: UUID
    workspace_id: UUID
    source_inbox_id: UUID | None
    source_url: str | None
    source_text: str | None
    title: str
    description: str
    priority: TaskPriority
    estimate_seconds: int | None
    status: TaskStatus
    due_date: date | None
    version: int
    created_at: UtcDateTime
    updated_at: UtcDateTime


class TaskPage(BaseModel):
    items: list[Task]
    next_cursor: UUID | None


class TaskNotFound(Exception):
    pass


class TaskService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def from_inbox(self, scope: UUID, entry: UUID) -> Task:
        with self.engine.begin() as connection:
            source = connection.execute(
                select(inbox_items.c.body, inbox_items.c.kind).where(
                    inbox_items.c.workspace_id == scope,
                    inbox_items.c.id == entry,
                )
            ).one_or_none()
            if source is None:
                raise InboxNotFound
            now = datetime.now(UTC)
            # The unique workspace/source pair makes concurrent retries return the same task.
            statement = (
                insert(tasks)
                .values(
                    id=uuid4(),
                    workspace_id=scope,
                    source_inbox_id=entry,
                    source_url=source.body if source.kind == "link" else None,
                    source_text=source.body,
                    title=source.body.partition("\n")[0].strip()[:200],
                    description=source.body,
                    status="open",
                    due_date=None,
                    version=1,
                    created_at=now,
                    updated_at=now,
                )
                .on_conflict_do_nothing(constraint="uq_task_source_inbox")
                .returning(tasks)
            )
            row = connection.execute(statement).mappings().one_or_none()
            if row is None:
                row = (
                    connection.execute(
                        select(tasks).where(
                            tasks.c.workspace_id == scope,
                            tasks.c.source_inbox_id == entry,
                        )
                    )
                    .mappings()
                    .one()
                )
            return Task.model_validate(dict(row))

    def get(self, scope: UUID, task_id: UUID) -> Task:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    select(tasks).where(
                        tasks.c.workspace_id == scope,
                        tasks.c.id == task_id,
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise TaskNotFound
        return Task.model_validate(dict(row))

    def list_today(
        self,
        scope: UUID,
        day: date,
        include_completed: bool,
        after: UUID | None,
        limit: int,
    ) -> TaskPage:
        query = select(tasks).where(
            tasks.c.workspace_id == scope,
            or_(tasks.c.due_date <= day, tasks.c.due_date.is_(None)),
        )
        if not include_completed:
            query = query.where(tasks.c.status == "open")
        if after is not None:
            query = query.where(tasks.c.id > after)
        with self.engine.connect() as connection:
            rows = connection.execute(query.order_by(tasks.c.id).limit(limit + 1)).mappings().all()
        return TaskPage(
            items=[Task.model_validate(dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    def change(
        self,
        scope: UUID,
        task_id: UUID,
        version: int,
        status: TaskStatus,
        due_date: date | None,
    ) -> Task:
        return self._apply(scope, task_id, version, {"status": status, "due_date": due_date})

    def edit_details(self, scope: UUID, task_id: UUID, version: int, details: TaskDetails) -> Task:
        return self._apply(scope, task_id, version, details.model_dump())

    def _apply(self, scope: UUID, task_id: UUID, version: int, changes: dict[str, object]) -> Task:
        conditions = (tasks.c.workspace_id == scope, tasks.c.id == task_id)
        with self.engine.begin() as connection:
            row = (
                connection.execute(
                    update(tasks)
                    .where(
                        *conditions,
                        tasks.c.version == version,
                    )
                    .values(
                        **changes,
                        version=tasks.c.version + 1,
                        updated_at=func.greatest(tasks.c.updated_at, datetime.now(UTC)),
                    )
                    .returning(tasks)
                )
                .mappings()
                .one_or_none()
            )
            if row is not None:
                return Task.model_validate(dict(row))
            if (
                connection.execute(select(tasks.c.id).where(*conditions)).scalar_one_or_none()
                is None
            ):
                raise TaskNotFound
            raise VersionConflict
