from uuid import UUID

from sqlalchemy import ColumnElement, Select, and_, or_, select

from .schema import project_members, projects


class ProjectNotFound(Exception):
    pass


def project_access(scope: UUID, actor: UUID, *, write: bool = False) -> ColumnElement[bool]:
    owner = projects.c.creator_id == actor
    if write:
        return and_(projects.c.workspace_id == scope, owner)
    shared = (
        select(project_members.c.user_id)
        .where(
            project_members.c.workspace_id == projects.c.workspace_id,
            project_members.c.project_id == projects.c.id,
            project_members.c.user_id == actor,
        )
        .exists()
    )
    return and_(projects.c.workspace_id == scope, or_(owner, shared))


def visible_project_choices(
    scope: UUID, actor: UUID, *, write: bool = False
) -> Select[tuple[UUID, str]]:
    return select(projects.c.id, projects.c.name).where(project_access(scope, actor, write=write))
