from datetime import date
from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StringConstraints, field_validator
from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    Engine,
    ForeignKey,
    Index,
    Table,
    Text,
    Uuid,
    literal,
    select,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import insert

from synapsex.identity.schema import metadata
from synapsex.modules.planning.inbox import IdempotencyConflict, VersionConflict

NoteStatus = Literal["active", "completed", "archived"]

notes = Table(
    "notes",
    metadata,
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("title", Text, nullable=False),
    Column("body", Text, nullable=False),
    Column("status", Text, nullable=False),
    Column("priority", Text, nullable=False),
    Column("due_date", Date),
    Column("pinned", Boolean, nullable=False),
    Column("version", BigInteger, nullable=False),
    Column("creation_digest", Text, nullable=False),
    Index("ix_notes_status_order", "workspace_id", "status", "pinned", "id"),
)


class WorkspaceNoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    body: str = Field(max_length=20_000)
    status: NoteStatus = "active"
    priority: Literal["low", "normal", "high"] = "normal"
    due_date: date | None = None
    pinned: StrictBool = False

    @field_validator("title", "body")
    @classmethod
    def reject_null(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Текст содержит недопустимый символ")
        return value


class NoteSummary(BaseModel):
    id: UUID
    title: str
    status: NoteStatus
    priority: Literal["low", "normal", "high"]
    due_date: date | None
    pinned: bool


class Note(NoteSummary):
    body: str
    version: int


class NotePage(BaseModel):
    items: list[NoteSummary]
    next_cursor: UUID | None


class NoteNotFound(Exception):
    pass


note = notes.c


class Notes:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def list(self, scope: UUID, status: NoteStatus, after: UUID | None, limit: int) -> NotePage:
        conditions = (note.workspace_id == scope, note.status == status)
        query = select(
            note.id, note.title, note.status, note.priority, note.due_date, note.pinned
        ).where(*conditions)
        with self.engine.connect() as connection:
            if after is not None:
                pinned = connection.scalar(select(note.pinned).where(*conditions, note.id == after))
                if pinned is None:
                    raise NoteNotFound
                query = query.where(
                    tuple_(note.pinned, note.id) < tuple_(literal(pinned), literal(after))
                )
            rows = (
                connection.execute(
                    query.order_by(note.pinned.desc(), note.id.desc()).limit(limit + 1)
                )
                .mappings()
                .all()
            )
        return NotePage(
            items=[NoteSummary.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        )

    def get(self, scope: UUID, note_id: UUID) -> Note:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    select(notes).where(note.workspace_id == scope, note.id == note_id)
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise NoteNotFound
        return Note.model_validate(row)

    def create(self, scope: UUID, key: UUID, payload: WorkspaceNoteInput) -> Note:
        digest = sha256(payload.model_dump_json().encode()).hexdigest()
        with self.engine.begin() as connection:
            row = (
                connection.execute(
                    insert(notes)
                    .values(
                        workspace_id=scope,
                        id=key,
                        version=1,
                        creation_digest=digest,
                        **payload.model_dump(),
                    )
                    .on_conflict_do_nothing()
                    .returning(notes)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                # Compare against the original request even if the note was later edited.
                row = (
                    connection.execute(
                        select(notes).where(note.workspace_id == scope, note.id == key)
                    )
                    .mappings()
                    .one()
                )
                if row.creation_digest != digest:
                    raise IdempotencyConflict
        return Note.model_validate(row)

    def change(self, scope: UUID, note_id: UUID, version: int, payload: WorkspaceNoteInput) -> Note:
        conditions = (note.workspace_id == scope, note.id == note_id)
        with self.engine.begin() as connection:
            row = (
                connection.execute(
                    update(notes)
                    .where(*conditions, note.version == version)
                    .values(**payload.model_dump(), version=note.version + 1)
                    .returning(notes)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                if connection.scalar(select(note.id).where(*conditions)) is None:
                    raise NoteNotFound
                raise VersionConflict
        return Note.model_validate(row)
