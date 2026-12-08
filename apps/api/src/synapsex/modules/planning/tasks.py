from datetime import UTC, date, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import (
    ColumnElement,
    Connection,
    Engine,
    RowMapping,
    and_,
    case,
    delete,
    func,
    literal,
    or_,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import aggregate_order_by, insert

from synapsex.api_contract import UtcDateTime
from synapsex.modules.projects.access import ProjectNotFound, visible_project_choices

from .inbox import InboxNotFound, VersionConflict
from .schema import inbox_items, task_tags, tasks

TaskStatus = Literal["open", "completed"]
TaskPriority = Literal["low", "normal", "high"]
TaskSort = Literal["newest", "due", "title"]
TaskAction = Literal["archive", "restore", "complete", "reopen"]
TaskTag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]


class TaskDetails(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    description: str = Field(max_length=5000)
    priority: TaskPriority
    estimate_seconds: int | None = Field(ge=60, le=35_996_400, multiple_of=60)
    start_date: date | None = None
    parent_id: UUID | None = None
    project_id: UUID | None = None
    tags: list[TaskTag] = Field(default_factory=list, max_length=10)

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, values: list[str]) -> list[str]:
        normalized = [value.lower() for value in values]
        if any(
            len(value) > 32 or "," in value or any(ord(char) < 32 for char in value)
            for value in normalized
        ):
            raise ValueError("Invalid task tag")
        return sorted(set(normalized))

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
    start_date: date | None
    archived_at: UtcDateTime | None
    parent_id: UUID | None
    parent_title: str | None
    tags: list[str]
    version: int
    created_at: UtcDateTime
    updated_at: UtcDateTime


class TaskPage(BaseModel):
    items: list[Task]
    next_cursor: UUID | None


class TaskNotFound(Exception):
    pass


class ArchivedTask(Exception):
    pass


class InvalidTaskCursor(Exception):
    pass


class TaskSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    version: int = Field(strict=True, ge=1, le=2**63 - 1)


class TaskBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: TaskAction
    items: list[TaskSelection] = Field(min_length=1, max_length=50)

    @field_validator("items")
    @classmethod
    def unique_items(cls, items: list[TaskSelection]) -> list[TaskSelection]:
        if len({item.id for item in items}) != len(items):
            raise ValueError("Повторяющиеся задачи в выборе")
        return items


class InvalidTaskParent(Exception):
    pass


class TaskHierarchyCycle(Exception):
    pass


class TaskOption(BaseModel):
    id: UUID
    title: str


class TaskOptions(BaseModel):
    items: list[TaskOption]
    next_cursor: UUID | None


class TaskProject(BaseModel):
    id: UUID
    name: str


class ProjectUpcomingTask(TaskOption):
    day: date


parent_task = tasks.alias("parent_task")
tag_list = (
    select(func.array_agg(aggregate_order_by(task_tags.c.tag, task_tags.c.tag)))
    .where(
        task_tags.c.workspace_id == tasks.c.workspace_id,
        task_tags.c.task_id == tasks.c.id,
    )
    .scalar_subquery()
)
task_rows = select(
    tasks, parent_task.c.title.label("parent_title"), tag_list.label("tags")
).outerjoin(
    parent_task,
    and_(parent_task.c.workspace_id == tasks.c.workspace_id, parent_task.c.id == tasks.c.parent_id),
)


def read_task(row: RowMapping) -> Task:
    return Task.model_validate({**row, "tags": row["tags"] or []})


def next_task_day(day: date, *, include_today: bool = False) -> ColumnElement[date]:
    # PostgreSQL LEAST ignores NULL. Drop past dates before choosing the first remaining one.
    due_matches = tasks.c.due_date >= day if include_today else tasks.c.due_date > day
    start_matches = tasks.c.start_date >= day if include_today else tasks.c.start_date > day
    return func.least(
        case((due_matches, tasks.c.due_date)),
        case((start_matches, tasks.c.start_date)),
    )


def load_task(connection: Connection, scope: UUID, task_id: UUID) -> Task:
    row = (
        connection.execute(
            task_rows.where(
                tasks.c.workspace_id == scope,
                tasks.c.id == task_id,
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        raise TaskNotFound
    return read_task(row)


def check_parent(connection: Connection, scope: UUID, task_id: UUID, parent: UUID | None) -> None:
    # Serialize relationship changes per workspace, then read the current ancestry.
    connection.execute(
        select(
            func.pg_advisory_xact_lock(
                func.hashtextextended(
                    f"synapsex:task-parent:{scope}",
                    0,
                )
            )
        )
    )
    if parent is None:
        return
    ancestors = (
        select(tasks.c.id, tasks.c.parent_id)
        .where(
            tasks.c.workspace_id == scope,
            tasks.c.id == parent,
        )
        .cte("ancestors", recursive=True)
    )
    ancestors = ancestors.union(
        select(tasks.c.id, tasks.c.parent_id)
        .join(ancestors, tasks.c.id == ancestors.c.parent_id)
        .where(tasks.c.workspace_id == scope)
    )
    count, cycle = connection.execute(
        select(func.count(), func.bool_or(ancestors.c.id == task_id)).select_from(ancestors)
    ).one()
    if count == 0:
        raise InvalidTaskParent
    if cycle:
        raise TaskHierarchyCycle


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
            return load_task(connection, scope, row["id"])

    def get(self, scope: UUID, task_id: UUID) -> Task:
        with self.engine.connect() as connection:
            return load_task(connection, scope, task_id)

    def get_project(self, scope: UUID, actor: UUID, task_id: UUID) -> TaskProject | None:
        # The task editor only exposes links the current user can change.
        visible = visible_project_choices(scope, actor, write=True).subquery()
        query = (
            select(visible.c.id, visible.c.name)
            .select_from(tasks.outerjoin(visible, tasks.c.project_id == visible.c.id))
            .where(tasks.c.workspace_id == scope, tasks.c.id == task_id)
        )
        with self.engine.connect() as connection:
            row = connection.execute(query).mappings().one_or_none()
        if row is None:
            raise TaskNotFound
        return TaskProject.model_validate(row) if row.id is not None else None

    def project_upcoming(
        self, scope: UUID, actor: UUID, project_id: UUID, day: date, limit: int
    ) -> list[ProjectUpcomingTask]:
        next_day = next_task_day(day, include_today=True)
        visible = visible_project_choices(scope, actor).subquery()
        query = (
            select(tasks.c.id, tasks.c.title, next_day.label("day"))
            .select_from(tasks.join(visible, tasks.c.project_id == visible.c.id))
            .where(
                tasks.c.workspace_id == scope,
                tasks.c.project_id == project_id,
                tasks.c.status == "open",
                tasks.c.archived_at.is_(None),
                next_day.is_not(None),
            )
            .order_by(next_day, tasks.c.id)
            .limit(limit)
        )
        with self.engine.connect() as connection:
            rows = connection.execute(query).mappings().all()
        return [ProjectUpcomingTask.model_validate(row) for row in rows]

    def options(
        self, scope: UUID, after: UUID | None, limit: int, *, open_only: bool = False
    ) -> TaskOptions:
        query = select(tasks.c.id, tasks.c.title).where(tasks.c.workspace_id == scope)
        if open_only:
            query = query.where(tasks.c.status == "open", tasks.c.archived_at.is_(None))
        if after is not None:
            query = query.where(tasks.c.id > after)
        with self.engine.connect() as connection:
            rows = connection.execute(query.order_by(tasks.c.id).limit(limit + 1)).mappings().all()
        return TaskOptions(
            items=[TaskOption.model_validate(dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    def list_today(
        self,
        scope: UUID,
        day: date,
        include_completed: bool,
        after: UUID | None,
        limit: int,
        priority: TaskPriority | None = None,
        tag: str | None = None,
    ) -> TaskPage:
        query = task_rows.where(
            tasks.c.workspace_id == scope,
            tasks.c.archived_at.is_(None),
            or_(
                tasks.c.due_date <= day,
                tasks.c.start_date <= day,
                and_(tasks.c.due_date.is_(None), tasks.c.start_date.is_(None)),
            ),
        )
        if not include_completed:
            query = query.where(tasks.c.status == "open")
        if priority is not None:
            query = query.where(tasks.c.priority == priority)
        if tag is not None:
            query = query.where(
                select(task_tags.c.task_id)
                .where(
                    task_tags.c.workspace_id == scope,
                    task_tags.c.task_id == tasks.c.id,
                    task_tags.c.tag == tag.lower(),
                )
                .exists()
            )
        if after is not None:
            query = query.where(tasks.c.id > after)
        with self.engine.connect() as connection:
            rows = connection.execute(query.order_by(tasks.c.id).limit(limit + 1)).mappings().all()
        return TaskPage(
            items=[read_task(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    def list_upcoming(self, scope: UUID, day: date, after: UUID | None, limit: int) -> TaskPage:
        future_due = tasks.c.due_date > day
        future_start = tasks.c.start_date > day
        planned_day = next_task_day(day)
        conditions = (
            tasks.c.workspace_id == scope,
            tasks.c.archived_at.is_(None),
            tasks.c.status == "open",
            or_(future_due, future_start),
        )
        query = task_rows.where(*conditions)
        with self.engine.connect() as connection:
            if after is not None:
                # Resolve the position inside the same workspace and date filter.
                anchor = connection.execute(
                    select(planned_day).where(*conditions, tasks.c.id == after)
                ).scalar_one_or_none()
                if anchor is None:
                    raise InvalidTaskCursor
                query = query.where(
                    tuple_(planned_day, tasks.c.id) > tuple_(literal(anchor), literal(after))
                )
            rows = (
                connection.execute(query.order_by(planned_day, tasks.c.id).limit(limit + 1))
                .mappings()
                .all()
            )
        return TaskPage(
            items=[read_task(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    def list_calendar(
        self, scope: UUID, start: date, end: date, after: UUID | None, limit: int
    ) -> TaskPage:
        # Half-open bounds let adjacent periods meet without sharing a boundary day.
        query = task_rows.where(
            tasks.c.workspace_id == scope,
            tasks.c.archived_at.is_(None),
            or_(
                and_(tasks.c.start_date >= start, tasks.c.start_date < end),
                and_(tasks.c.due_date >= start, tasks.c.due_date < end),
            ),
        )
        if after is not None:
            query = query.where(tasks.c.id > after)
        with self.engine.connect() as connection:
            rows = connection.execute(query.order_by(tasks.c.id).limit(limit + 1)).mappings().all()
        return TaskPage(
            items=[read_task(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    def list_all(
        self,
        scope: UUID,
        archived: bool,
        sort: TaskSort,
        after: UUID | None,
        limit: int,
        priority: TaskPriority | None,
        tag: str | None,
    ) -> TaskPage:
        group = tasks.c.archived_at.is_not(None) if archived else tasks.c.archived_at.is_(None)
        conditions = (tasks.c.workspace_id == scope, group)
        query = task_rows.where(*conditions)
        if priority is not None:
            query = query.where(tasks.c.priority == priority)
        if tag is not None:
            query = query.where(
                select(task_tags.c.task_id)
                .where(
                    task_tags.c.workspace_id == scope,
                    task_tags.c.task_id == tasks.c.id,
                    task_tags.c.tag == tag.lower(),
                )
                .exists()
            )

        sort_column = {
            "newest": tasks.c.created_at,
            "due": func.coalesce(tasks.c.due_date, literal(date.max)),
            "title": func.lower(tasks.c.title),
        }[sort]
        with self.engine.connect() as connection:
            if after is not None:
                # The cursor anchor is accepted only from the same workspace and archive view.
                anchor = connection.execute(
                    select(sort_column).select_from(tasks).where(*conditions, tasks.c.id == after)
                ).scalar_one_or_none()
                if anchor is None:
                    raise InvalidTaskCursor
                position = tuple_(sort_column, tasks.c.id)
                cursor = tuple_(literal(anchor), literal(after))
                query = query.where(position < cursor if sort == "newest" else position > cursor)
            ordering = (
                (sort_column.desc(), tasks.c.id.desc())
                if sort == "newest"
                else (sort_column, tasks.c.id)
            )
            rows = connection.execute(query.order_by(*ordering).limit(limit + 1)).mappings().all()
        return TaskPage(
            items=[read_task(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    def bulk(self, scope: UUID, batch: TaskBatch) -> int:
        expected = {item.id: item.version for item in batch.items}
        now = datetime.now(UTC)
        with self.engine.begin() as connection:
            # Lock rows in one order so overlapping batches cannot deadlock on task locks.
            rows = connection.execute(
                select(tasks.c.id, tasks.c.version, tasks.c.status, tasks.c.archived_at)
                .where(tasks.c.workspace_id == scope, tasks.c.id.in_(expected))
                .order_by(tasks.c.id)
                .with_for_update()
            ).all()
            if len(rows) != len(expected):
                raise TaskNotFound
            if any(row.version != expected[row.id] for row in rows):
                raise VersionConflict
            if batch.action in {"complete", "reopen"}:
                if any(row.archived_at is not None for row in rows):
                    raise ArchivedTask
                status = "completed" if batch.action == "complete" else "open"
                changes: dict[str, object] = {"status": status}
                ids = [row.id for row in rows if row.status != status]
            else:
                archiving = batch.action == "archive"
                changes = {"archived_at": now if archiving else None}
                ids = [row.id for row in rows if (row.archived_at is None) == archiving]
            if ids:
                connection.execute(
                    update(tasks)
                    .where(tasks.c.workspace_id == scope, tasks.c.id.in_(ids))
                    .values(
                        **changes,
                        version=tasks.c.version + 1,
                        updated_at=func.greatest(tasks.c.updated_at, now),
                    )
                )
        return len(ids)

    def change(
        self,
        scope: UUID,
        task_id: UUID,
        version: int,
        status: TaskStatus,
        due_date: date | None,
    ) -> Task:
        return self._apply(scope, task_id, version, {"status": status, "due_date": due_date})

    def edit_details(
        self, scope: UUID, task_id: UUID, version: int, details: TaskDetails, actor: UUID
    ) -> Task:
        changes: dict[str, object] = details.model_dump(exclude_unset=True, exclude={"tags"})
        return self._apply(scope, task_id, version, changes, details, actor)

    def _apply(
        self,
        scope: UUID,
        task_id: UUID,
        version: int,
        changes: dict[str, object],
        details: TaskDetails | None = None,
        actor: UUID | None = None,
    ) -> Task:
        conditions = (tasks.c.workspace_id == scope, tasks.c.id == task_id)
        with self.engine.begin() as connection:
            project_access = None
            if details is not None and "project_id" in changes:
                # Check both ends of a reassignment. Omitted project fields leave the link alone
                # and allow existing clients to continue editing workspace-owned task details.
                if actor is None:
                    raise ProjectNotFound
                visible = visible_project_choices(scope, actor, write=True).subquery()
                visible_ids = select(visible.c.id)
                if (
                    details.project_id is not None
                    and connection.scalar(visible_ids.where(visible.c.id == details.project_id))
                    is None
                ):
                    raise ProjectNotFound
                project_access = or_(
                    tasks.c.project_id.is_(None), tasks.c.project_id.in_(visible_ids)
                )
            if details is not None and "parent_id" in changes:
                check_parent(connection, scope, task_id, details.parent_id)
            writable = [*conditions, tasks.c.version == version, tasks.c.archived_at.is_(None)]
            if project_access is not None:
                writable.append(project_access)
            row = (
                connection.execute(
                    update(tasks)
                    .where(*writable)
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
                if details is not None and "tags" in details.model_fields_set:
                    connection.execute(
                        delete(task_tags).where(
                            task_tags.c.workspace_id == scope,
                            task_tags.c.task_id == task_id,
                        )
                    )
                    if details.tags:
                        connection.execute(
                            task_tags.insert(),
                            [
                                {"workspace_id": scope, "task_id": task_id, "tag": tag}
                                for tag in details.tags
                            ],
                        )
                return load_task(connection, scope, task_id)
            current = connection.execute(
                select(tasks.c.archived_at, tasks.c.version).where(*conditions)
            ).one_or_none()
            if current is None:
                raise TaskNotFound
            if current.archived_at is not None:
                raise ArchivedTask
            if project_access is not None and current.version == version:
                raise ProjectNotFound
            raise VersionConflict
