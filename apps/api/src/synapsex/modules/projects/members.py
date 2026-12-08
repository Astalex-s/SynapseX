from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, StringConstraints
from sqlalchemy import Engine, delete, select
from sqlalchemy.dialects.postgresql import insert

from synapsex.identity.credentials import normalize_email
from synapsex.identity.schema import memberships, users

from .milestones import require_project
from .schema import project_members


class ProjectMemberChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=254)]
    password: SecretStr = Field(min_length=1, max_length=1024, repr=False)
    grant: StrictBool


class WorkspaceMemberNotFound(Exception):
    pass


def change_project_access(
    engine: Engine, scope: UUID, actor: UUID, project_id: UUID, payload: ProjectMemberChange
) -> None:
    with engine.begin() as connection:
        require_project(connection, scope, actor, project_id, write=True)
        member = connection.scalar(
            select(memberships.c.user_id)
            .join(users, users.c.id == memberships.c.user_id)
            .where(
                memberships.c.workspace_id == scope,
                users.c.email == normalize_email(payload.email),
                users.c.id != actor,
            )
        )
        if member is None:
            raise WorkspaceMemberNotFound
        if payload.grant:
            connection.execute(
                insert(project_members)
                .values(workspace_id=scope, project_id=project_id, user_id=member)
                .on_conflict_do_nothing()
            )
        else:
            connection.execute(
                delete(project_members).where(
                    project_members.c.workspace_id == scope,
                    project_members.c.project_id == project_id,
                    project_members.c.user_id == member,
                )
            )
