from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, select

from .schema import projects


class ProjectNotFound(Exception):
    pass


def project_access(scope: UUID, actor: UUID) -> ColumnElement[bool]:
    return and_(projects.c.workspace_id == scope, projects.c.creator_id == actor)


def visible_project_choices(scope: UUID, actor: UUID) -> Select[tuple[UUID, str]]:
    return select(projects.c.id, projects.c.name).where(project_access(scope, actor))
