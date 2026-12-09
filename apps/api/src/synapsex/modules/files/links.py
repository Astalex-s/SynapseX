from typing import Literal
from uuid import UUID

from sqlalchemy import (
    Column,
    ColumnElement,
    Connection,
    ForeignKeyConstraint,
    Index,
    Table,
    Uuid,
    select,
)

from synapsex.identity.schema import metadata
from synapsex.modules.crm.schema import orders
from synapsex.modules.knowledge.notes import notes
from synapsex.modules.projects.access import project_access
from synapsex.modules.projects.schema import projects

Target = Literal["note", "project", "order"]
targets = {"note": notes, "project": projects, "order": orders}


def link_table(kind: str, target: Table) -> Table:
    name = f"{kind}_files"
    return Table(
        name,
        metadata,
        Column("workspace_id", Uuid, primary_key=True),
        Column("target_id", Uuid, primary_key=True),
        Column("file_id", Uuid, primary_key=True),
        ForeignKeyConstraint(
            ["workspace_id", "target_id"],
            [f"{target.name}.workspace_id", f"{target.name}.id"],
            name=f"fk_{name}_target",
        ),
        ForeignKeyConstraint(
            ["workspace_id", "file_id"],
            ["files.workspace_id", "files.id"],
            name=f"fk_{name}_file",
        ),
        Index(f"ix_{name}_file", "workspace_id", "file_id"),
    )


links = {kind: link_table(kind, target) for kind, target in targets.items()}


class TargetNotFound(Exception):
    pass


def require_target(
    db: Connection, scope: UUID, actor: UUID, kind: Target, target_id: UUID, *, write: bool = False
) -> None:
    target = targets[kind]
    query = select(target.c.id).where(target.c.workspace_id == scope, target.c.id == target_id)
    if kind == "project":
        query = query.where(project_access(scope, actor, write=write))
    if db.scalar(query) is None:
        raise TargetNotFound


def file_access(
    scope: UUID, actor: UUID, file_id: ColumnElement[UUID], *, write: bool = False
) -> ColumnElement[bool]:
    project_links = links["project"]
    allowed = select(projects.c.id).where(project_access(scope, actor, write=write))
    # Notes and orders already use workspace-wide access. A private project link
    # restricts the whole file, even if a note or order points to it as well.
    return (
        ~select(project_links.c.file_id)
        .where(
            project_links.c.workspace_id == scope,
            project_links.c.file_id == file_id,
            project_links.c.target_id.not_in(allowed),
        )
        .exists()
    )
