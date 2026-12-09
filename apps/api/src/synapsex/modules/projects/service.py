from datetime import UTC, datetime
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints
from sqlalchemy import Engine, and_, literal, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import UtcDateTime
from synapsex.modules.crm.orders import OrderService
from synapsex.modules.planning.inbox import IdempotencyConflict, VersionConflict

from .access import ProjectNotFound, project_access
from .milestones import MilestoneService
from .schema import portfolio_drafts, portfolio_publications, projects

TextWithoutNull = Annotated[str, StringConstraints(pattern=r"^[^\x00]*$")]


class ProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[
        TextWithoutNull, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
    ]
    description: TextWithoutNull = Field(default="", max_length=50_000)


class ProjectSummary(BaseModel):
    id: UUID
    order_id: UUID | None
    name: str
    created_at: UtcDateTime
    project_owner: bool = True


class Project(ProjectSummary):
    description: str
    archived_at: UtcDateTime | None
    completed_at: UtcDateTime | None = None
    version: int


class ProjectArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    archived: StrictBool


class ProjectCompletion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    completed: StrictBool


class PortfolioDraft(BaseModel):
    title: str
    body: str
    version: int = 1
    publication_id: UUID | None = None


class ProjectNotCompleted(Exception):
    pass


class ProjectPage(BaseModel):
    items: list[ProjectSummary]
    next_cursor: UUID | None


project = projects.c


class ProjectService:
    def __init__(self, engine: Engine, orders: OrderService) -> None:
        self.engine = engine
        self.orders = orders
        self.milestones = MilestoneService(engine)

    def create(self, scope: UUID, actor: UUID, key: UUID, payload: ProjectInput) -> Project:
        digest = sha256(payload.model_dump_json().encode()).hexdigest()
        with self.engine.begin() as connection:
            row = (
                connection.execute(
                    insert(projects)
                    .values(
                        workspace_id=scope,
                        id=uuid4(),
                        creator_id=actor,
                        creation_key=key,
                        creation_digest=digest,
                        **payload.model_dump(),
                        created_at=datetime.now(UTC),
                    )
                    .on_conflict_do_nothing(constraint="uq_project_creation")
                    .returning(projects)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                # The key belongs to the creator, so different users can retry independently.
                row = (
                    connection.execute(
                        select(projects).where(
                            project.workspace_id == scope,
                            project.creator_id == actor,
                            project.creation_key == key,
                        )
                    )
                    .mappings()
                    .one()
                )
                if row.creation_digest != digest:
                    raise IdempotencyConflict
        return Project.model_validate(row)

    def from_order(self, scope: UUID, actor: UUID, order_id: UUID) -> Project:
        source = self.orders.get(scope, order_id)
        with self.engine.begin() as connection:
            # The unique constraint serializes competing conversions. A fresh SELECT
            # after DO NOTHING observes the winner without updating its project.
            row = (
                connection.execute(
                    insert(projects)
                    .values(
                        workspace_id=scope,
                        id=uuid4(),
                        creator_id=actor,
                        order_id=source.id,
                        name=source.title,
                        description=source.description,
                        created_at=datetime.now(UTC),
                    )
                    .on_conflict_do_nothing(constraint="uq_project_order")
                    .returning(projects)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                row = (
                    connection.execute(
                        select(projects).where(
                            project_access(scope, actor, write=True),
                            project.order_id == order_id,
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                if row is None:
                    raise ProjectNotFound
        return Project.model_validate(row)

    def get(self, scope: UUID, actor: UUID, project_id: UUID) -> Project:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    select(projects).where(
                        project_access(scope, actor),
                        project.id == project_id,
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ProjectNotFound
        return Project.model_validate(row).model_copy(
            update={"project_owner": row.creator_id == actor}
        )

    def set_archived(
        self, scope: UUID, actor: UUID, project_id: UUID, version: int, archived: bool
    ) -> Project:
        return self._set_timestamp(scope, actor, project_id, version, "archived_at", archived)

    def set_completed(
        self, scope: UUID, actor: UUID, project_id: UUID, version: int, completed: bool
    ) -> Project:
        return self._set_timestamp(scope, actor, project_id, version, "completed_at", completed)

    def _set_timestamp(
        self,
        scope: UUID,
        actor: UUID,
        project_id: UUID,
        version: int,
        field: Literal["archived_at", "completed_at"],
        enabled: bool,
    ) -> Project:
        access = (project_access(scope, actor, write=True), project.id == project_id)
        with self.engine.begin() as connection:
            row = (
                connection.execute(select(projects).where(*access).with_for_update())
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ProjectNotFound
            if row.version != version:
                raise VersionConflict
            if (row[field] is not None) != enabled:
                # Completion and archival are independent and preserve the record's links.
                row = (
                    connection.execute(
                        update(projects)
                        .where(*access)
                        .values(
                            {field: datetime.now(UTC) if enabled else None, "version": version + 1}
                        )
                        .returning(projects)
                    )
                    .mappings()
                    .one()
                )
        return Project.model_validate(row)

    def portfolio_draft(self, scope: UUID, actor: UUID, project_id: UUID) -> PortfolioDraft:
        draft = portfolio_drafts.c
        with self.engine.begin() as connection:
            source = connection.execute(
                select(project.name, project.completed_at)
                .where(project_access(scope, actor, write=True), project.id == project_id)
                .with_for_update()
            ).one_or_none()
            if source is None:
                raise ProjectNotFound
            query = select(portfolio_drafts).where(
                draft.workspace_id == scope, draft.project_id == project_id
            )
            existing = connection.execute(query).mappings().one_or_none()
            if existing is not None:
                published = portfolio_publications.c
                publication_id = connection.scalar(
                    select(published.id).where(
                        published.workspace_id == scope, published.project_id == project_id
                    )
                )
                return PortfolioDraft.model_validate(existing).model_copy(
                    update={"publication_id": publication_id}
                )
            if source.completed_at is None:
                raise ProjectNotCompleted
            # Descriptions, orders and attachments may contain private data.
            created = PortfolioDraft(title=source.name, body="")
            connection.execute(
                insert(portfolio_drafts).values(
                    workspace_id=scope,
                    project_id=project_id,
                    title=created.title,
                    body=created.body,
                )
            )
            return created

    def list(
        self, scope: UUID, actor: UUID, after: UUID | None, limit: int, *, archived: bool = False
    ) -> ProjectPage:
        group = project.archived_at.is_not(None) if archived else project.archived_at.is_(None)
        access = and_(project_access(scope, actor), group)
        query = select(
            project.id,
            project.order_id,
            project.name,
            project.created_at,
            (project.creator_id == actor).label("project_owner"),
        ).where(access)
        with self.engine.connect() as connection:
            if after is not None:
                cursor = connection.execute(
                    select(project.created_at).where(access, project.id == after)
                ).scalar_one_or_none()
                if cursor is None:
                    raise ProjectNotFound
                query = query.where(
                    tuple_(project.created_at, project.id) < tuple_(literal(cursor), literal(after))
                )
            rows = (
                connection.execute(
                    query.order_by(project.created_at.desc(), project.id.desc()).limit(limit + 1)
                )
                .mappings()
                .all()
            )
        return ProjectPage(
            items=[ProjectSummary.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        )
