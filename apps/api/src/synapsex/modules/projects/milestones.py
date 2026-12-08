from datetime import UTC, date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StrictBool, StringConstraints, field_validator
from sqlalchemy import Connection, Engine, func, literal, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import UtcDateTime
from synapsex.modules.planning.inbox import IdempotencyConflict, VersionConflict

from .access import ProjectNotFound, project_access
from .schema import project_milestones, projects


class MilestoneInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    due_date: date | None = None

    @field_validator("title")
    @classmethod
    def reject_null(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Название содержит недопустимый символ")
        return value


class MilestoneChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    completed: StrictBool


class Milestone(MilestoneInput):
    model_config = ConfigDict(extra="ignore")
    id: UUID
    completed_at: UtcDateTime | None
    version: int


class MilestonePage(BaseModel):
    items: list[Milestone]
    next_cursor: UUID | None


class MilestoneNotFound(Exception):
    pass


class InvalidMilestoneCursor(Exception):
    pass


milestone = project_milestones.c


def require_project(
    connection: Connection, scope: UUID, actor: UUID, project_id: UUID, *, write: bool = False
) -> None:
    if (
        connection.scalar(
            select(projects.c.id).where(
                project_access(scope, actor, write=write), projects.c.id == project_id
            )
        )
        is None
    ):
        raise ProjectNotFound


class MilestoneService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def list(
        self, scope: UUID, actor: UUID, project_id: UUID, after: UUID | None, limit: int
    ) -> MilestonePage:
        conditions = (milestone.workspace_id == scope, milestone.project_id == project_id)
        query = select(project_milestones).where(*conditions)
        with self.engine.connect() as connection:
            require_project(connection, scope, actor, project_id)
            if after is not None:
                cursor = connection.scalar(
                    select(milestone.created_at).where(*conditions, milestone.id == after)
                )
                if cursor is None:
                    raise InvalidMilestoneCursor
                query = query.where(
                    tuple_(milestone.created_at, milestone.id)
                    < tuple_(literal(cursor), literal(after))
                )
            rows = (
                connection.execute(
                    query.order_by(milestone.created_at.desc(), milestone.id.desc()).limit(
                        limit + 1
                    )
                )
                .mappings()
                .all()
            )
        return MilestonePage(
            items=[Milestone.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        )

    def create(
        self, scope: UUID, actor: UUID, project_id: UUID, key: UUID, payload: MilestoneInput
    ) -> Milestone:
        now = datetime.now(UTC)
        with self.engine.begin() as connection:
            require_project(connection, scope, actor, project_id, write=True)
            row = (
                connection.execute(
                    insert(project_milestones)
                    .values(
                        workspace_id=scope,
                        project_id=project_id,
                        id=key,
                        **payload.model_dump(),
                        created_at=now,
                        updated_at=now,
                        version=1,
                    )
                    .on_conflict_do_nothing(
                        index_elements=[milestone.workspace_id, milestone.project_id, milestone.id]
                    )
                    .returning(project_milestones)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                # Completion leaves the original creation fields available for replay checks.
                row = (
                    connection.execute(
                        select(project_milestones).where(
                            milestone.workspace_id == scope,
                            milestone.project_id == project_id,
                            milestone.id == key,
                        )
                    )
                    .mappings()
                    .one()
                )
                if (row.title, row.due_date) != (payload.title, payload.due_date):
                    raise IdempotencyConflict
        return Milestone.model_validate(row)

    def change(
        self,
        scope: UUID,
        actor: UUID,
        project_id: UUID,
        milestone_id: UUID,
        version: int,
        completed: bool,
    ) -> Milestone:
        conditions = (
            milestone.workspace_id == scope,
            milestone.project_id == project_id,
            milestone.id == milestone_id,
        )
        with self.engine.begin() as connection:
            require_project(connection, scope, actor, project_id, write=True)
            row = (
                connection.execute(select(project_milestones).where(*conditions).with_for_update())
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise MilestoneNotFound
            if row.version != version:
                raise VersionConflict
            if (row.completed_at is not None) != completed:
                now = datetime.now(UTC)
                row = (
                    connection.execute(
                        update(project_milestones)
                        .where(*conditions)
                        .values(
                            completed_at=now if completed else None,
                            version=milestone.version + 1,
                            updated_at=func.greatest(milestone.updated_at, now),
                        )
                        .returning(project_milestones)
                    )
                    .mappings()
                    .one()
                )
        return Milestone.model_validate(row)
