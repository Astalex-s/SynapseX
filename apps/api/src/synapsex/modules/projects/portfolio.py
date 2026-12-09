from typing import Annotated, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.modules.planning.inbox import VersionConflict

from .access import ProjectNotFound, project_access
from .schema import portfolio_drafts, portfolio_publications, projects


class PortfolioContent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    body: Annotated[str, StringConstraints(max_length=20_000)]

    @field_validator("title", "body")
    @classmethod
    def reject_null(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Текст содержит недопустимый символ")
        return value


class PublishedCase(BaseModel):
    title: str
    body: str


class CasePublication(BaseModel):
    id: UUID


class ConfirmCasePublication(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reviewed: Literal[True]


class CaseNotReady(Exception):
    pass


draft = portfolio_drafts.c
publication = portfolio_publications.c


class Portfolio:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def edit(
        self, scope: UUID, actor: UUID, project_id: UUID, version: int, content: PortfolioContent
    ) -> int:
        with self.engine.begin() as db:
            allowed = select(projects.c.id).where(project_access(scope, actor, write=True))
            filters = (
                draft.workspace_id == scope,
                draft.project_id == project_id,
                draft.project_id.in_(allowed),
            )
            changed = db.scalar(
                update(portfolio_drafts)
                .where(*filters, draft.version == version)
                .values(**content.model_dump(), version=draft.version + 1)
                .returning(draft.version)
            )
            if changed is None:
                if db.scalar(select(draft.version).where(*filters)) is None:
                    raise ProjectNotFound
                raise VersionConflict
            return int(changed)

    def publish(self, scope: UUID, actor: UUID, project_id: UUID, version: int) -> CasePublication:
        with self.engine.begin() as db:
            project = db.execute(
                select(projects.c.completed_at)
                .where(project_access(scope, actor, write=True), projects.c.id == project_id)
                .with_for_update()
            ).one_or_none()
            if project is None:
                raise ProjectNotFound
            row = (
                db.execute(
                    select(portfolio_drafts)
                    .where(draft.workspace_id == scope, draft.project_id == project_id)
                    .with_for_update()
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise ProjectNotFound
            if row.version != version:
                raise VersionConflict
            if project.completed_at is None or not row.body.strip():
                raise CaseNotReady
            # Only the two reviewed fields reach the public snapshot.
            statement = (
                insert(portfolio_publications)
                .values(
                    id=uuid4(),
                    workspace_id=scope,
                    project_id=project_id,
                    title=row.title,
                    body=row.body,
                )
                .on_conflict_do_update(
                    constraint="uq_publication_project",
                    set_={"title": row.title, "body": row.body},
                )
                .returning(publication.id)
            )
            return CasePublication(id=db.execute(statement).scalar_one())

    def unpublish(self, scope: UUID, actor: UUID, project_id: UUID) -> None:
        with self.engine.begin() as db:
            allowed = db.scalar(
                select(projects.c.id)
                .where(project_access(scope, actor, write=True), projects.c.id == project_id)
                .with_for_update()
            )
            if allowed is None:
                raise ProjectNotFound
            db.execute(
                delete(portfolio_publications).where(
                    publication.workspace_id == scope, publication.project_id == project_id
                )
            )

    def get_public(self, case_id: UUID) -> PublishedCase:
        with self.engine.connect() as db:
            row = (
                db.execute(
                    select(publication.title, publication.body).where(publication.id == case_id)
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ProjectNotFound
        return PublishedCase.model_validate(row)
