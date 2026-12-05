from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator
from sqlalchemy import Engine, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import UtcDateTime
from synapsex.modules.planning.inbox import IdempotencyConflict, VersionConflict

from .schema import client_notes, clients

ClientKind = Literal["lead", "client"]
ClientStatus = Literal["new", "contacted", "active", "inactive", "archived"]


class ClientInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    kind: ClientKind
    status: ClientStatus
    company: Annotated[str, StringConstraints(max_length=200)]
    niche: Annotated[str, StringConstraints(max_length=200)]
    source: Annotated[str, StringConstraints(max_length=500)]
    contacts: Annotated[str, StringConstraints(max_length=4000)]
    message_template: Annotated[str, StringConstraints(max_length=8000)]

    @field_validator("name", "company", "niche", "source", "contacts", "message_template")
    @classmethod
    def reject_null(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Текст содержит недопустимый символ")
        return value


class Client(ClientInput):
    model_config = ConfigDict(extra="ignore")
    id: UUID
    version: int


class ClientSummary(BaseModel):
    id: UUID
    name: str
    company: str
    kind: ClientKind
    status: ClientStatus


class ClientsPage(BaseModel):
    items: list[ClientSummary]
    next_cursor: UUID | None


class NoteInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]

    @field_validator("body")
    @classmethod
    def reject_null(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Текст содержит недопустимый символ")
        return value


class ClientNote(NoteInput):
    model_config = ConfigDict(extra="ignore")
    id: UUID
    created_at: UtcDateTime


class NotesPage(BaseModel):
    items: list[ClientNote]
    next_cursor: UUID | None


class ClientNotFound(Exception):
    pass


contact = clients.c
note = client_notes.c


class ClientService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def list(
        self, scope: UUID, kind: ClientKind | None, search: str, after: UUID | None, limit: int
    ) -> ClientsPage:
        query = select(
            contact.id, contact.name, contact.company, contact.kind, contact.status
        ).where(contact.workspace_id == scope)
        if kind is not None:
            query = query.where(contact.kind == kind)
        if search:
            query = query.where(
                or_(
                    contact.name.icontains(search, autoescape=True),
                    contact.company.icontains(search, autoescape=True),
                )
            )
        if after is not None:
            query = query.where(contact.id > after)
        with self.engine.connect() as connection:
            rows = connection.execute(query.order_by(contact.id).limit(limit + 1)).mappings().all()
        return ClientsPage(
            items=[ClientSummary.model_validate(dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    def get(self, scope: UUID, key: UUID) -> Client:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    select(clients).where(
                        contact.workspace_id == scope,
                        contact.id == key,
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ClientNotFound
        return Client.model_validate(dict(row))

    def save(
        self, scope: UUID, key: UUID, payload: ClientInput, version: int | None = None
    ) -> Client:
        identity = (contact.workspace_id == scope, contact.id == key)
        values = payload.model_dump()
        with self.engine.begin() as connection:
            if version is not None:
                updated = (
                    connection.execute(
                        update(clients)
                        .where(*identity, contact.version == version)
                        .values(**values, version=contact.version + 1)
                        .returning(clients)
                    )
                    .mappings()
                    .one_or_none()
                )
                if updated is not None:
                    return Client.model_validate(dict(updated))
                if (
                    connection.execute(select(contact.id).where(*identity)).scalar_one_or_none()
                    is None
                ):
                    raise ClientNotFound
                raise VersionConflict
            digest = sha256(payload.model_dump_json().encode()).hexdigest()
            row = (
                connection.execute(
                    insert(clients)
                    .values(
                        **values,
                        workspace_id=scope,
                        id=key,
                        version=1,
                        creation_digest=digest,
                    )
                    .on_conflict_do_nothing(index_elements=[contact.workspace_id, contact.id])
                    .returning(clients)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                row = connection.execute(select(clients).where(*identity)).mappings().one()
                if row["creation_digest"] != digest:
                    raise IdempotencyConflict
        return Client.model_validate(dict(row))

    def notes(self, scope: UUID, key: UUID, after: UUID | None, limit: int) -> NotesPage:
        owned = (note.workspace_id == scope, note.client_id == key)
        with self.engine.connect() as connection:
            if (
                connection.execute(
                    select(contact.id).where(
                        contact.workspace_id == scope,
                        contact.id == key,
                    )
                ).scalar_one_or_none()
                is None
            ):
                raise ClientNotFound
            query = select(client_notes).where(*owned)
            if after is not None:
                anchor = connection.execute(
                    select(note.created_at).where(*owned, note.id == after)
                ).scalar_one_or_none()
                if anchor is None:
                    raise ClientNotFound
                query = query.where(
                    or_(note.created_at < anchor, (note.created_at == anchor) & (note.id < after))
                )
            rows = (
                connection.execute(
                    query.order_by(note.created_at.desc(), note.id.desc()).limit(limit + 1)
                )
                .mappings()
                .all()
            )
        return NotesPage(
            items=[ClientNote.model_validate(dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    def add_note(
        self, scope: UUID, key: UUID, actor: UUID, note_id: UUID, payload: NoteInput
    ) -> ClientNote:
        with self.engine.begin() as connection:
            if (
                connection.execute(
                    select(contact.id).where(
                        contact.workspace_id == scope,
                        contact.id == key,
                    )
                ).scalar_one_or_none()
                is None
            ):
                raise ClientNotFound
            row = (
                connection.execute(
                    insert(client_notes)
                    .values(
                        workspace_id=scope,
                        client_id=key,
                        id=note_id,
                        actor_id=actor,
                        body=payload.body,
                        created_at=func.clock_timestamp(),
                    )
                    .on_conflict_do_nothing(
                        index_elements=[note.workspace_id, note.client_id, note.id]
                    )
                    .returning(client_notes)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                row = (
                    connection.execute(
                        select(client_notes).where(
                            note.workspace_id == scope,
                            note.client_id == key,
                            note.id == note_id,
                        )
                    )
                    .mappings()
                    .one()
                )
                if row["body"] != payload.body:
                    raise IdempotencyConflict
        return ClientNote.model_validate(dict(row))
