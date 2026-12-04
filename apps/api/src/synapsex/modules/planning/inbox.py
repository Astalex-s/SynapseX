import base64
import binascii
import hashlib
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import Engine, RowMapping, func, insert, literal, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from synapsex.api_contract import UtcDateTime

from .schema import inbox_creations, inbox_items

InboxKind = Literal["text", "link"]


class InboxItem(BaseModel):
    id: UUID
    workspace_id: UUID
    body: str
    kind: InboxKind = "text"
    version: int
    created_at: UtcDateTime
    updated_at: UtcDateTime


class InboxPage(BaseModel):
    items: list[InboxItem]
    next_cursor: str | None


class IdempotencyConflict(Exception):
    pass


class InboxNotFound(Exception):
    pass


class VersionConflict(Exception):
    pass


def validate_link(body: str) -> str:
    try:
        if (
            any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in body)
            or "\\" in body
        ):
            raise ValueError
        url = urlsplit(body)
        if url.scheme not in {"http", "https"} or not url.hostname or "@" in url.netloc:
            raise ValueError
        # Accessing the port also rejects malformed or out-of-range values.
        _ = url.port
    except ValueError:
        raise ValueError("Ожидается URL http или https без данных для входа") from None
    return body


def encode_cursor(item: InboxItem) -> str:
    position = f"1|{item.workspace_id}|{item.created_at.isoformat()}|{item.id}"
    return base64.urlsafe_b64encode(position.encode()).decode().rstrip("=")


def decode_cursor(cursor: str, workspace_id: UUID) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        decoded = base64.b64decode(padded, altchars=b"-_", validate=True).decode()
        version, scope, timestamp, item_id = decoded.split("|")
        created_at = datetime.fromisoformat(timestamp)
        if version != "1" or UUID(scope) != workspace_id or created_at.utcoffset() is None:
            raise ValueError("Cursor scope or timestamp is invalid")
        return created_at.astimezone(UTC), UUID(item_id)
    except (ValueError, UnicodeError, binascii.Error, OverflowError) as error:
        raise ValueError("Invalid inbox cursor") from error


def read_item(row: RowMapping) -> InboxItem:
    return InboxItem.model_validate(dict(row))


class InboxService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def create(
        self, workspace_id: UUID, actor_id: UUID, key: UUID, body: str, kind: InboxKind = "text"
    ) -> InboxItem:
        now = datetime.now(UTC)
        item = InboxItem(
            id=uuid4(),
            workspace_id=workspace_id,
            body=body,
            kind=kind,
            version=1,
            created_at=now,
            updated_at=now,
        )
        # Keep the original digest for existing text receipts. NUL is excluded from all bodies.
        digest = hashlib.sha256((body if kind == "text" else f"link\x00{body}").encode()).digest()
        with self.engine.begin() as connection:
            # A competing request waits for the key reservation to commit or roll back.
            reserved = connection.execute(
                pg_insert(inbox_creations)
                .values(
                    workspace_id=workspace_id,
                    actor_id=actor_id,
                    idempotency_key=key,
                    item_id=item.id,
                    body_digest=digest,
                    response=item.model_dump(mode="json"),
                )
                .on_conflict_do_nothing(
                    index_elements=["workspace_id", "actor_id", "idempotency_key"]
                )
                .returning(inbox_creations.c.item_id)
            ).scalar_one_or_none()
            if reserved is None:
                replay = connection.execute(
                    select(inbox_creations.c.body_digest, inbox_creations.c.response).where(
                        inbox_creations.c.workspace_id == workspace_id,
                        inbox_creations.c.actor_id == actor_id,
                        inbox_creations.c.idempotency_key == key,
                    )
                ).one()
                if replay.body_digest != digest:
                    raise IdempotencyConflict
                return InboxItem.model_validate(replay.response)
            connection.execute(insert(inbox_items).values(**item.model_dump(), created_by=actor_id))
        return item

    def get(self, workspace_id: UUID, item_id: UUID) -> InboxItem:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    select(inbox_items).where(
                        inbox_items.c.workspace_id == workspace_id, inbox_items.c.id == item_id
                    )
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise InboxNotFound
        return read_item(row)

    def list(
        self, workspace_id: UUID, limit: int, after: tuple[datetime, UUID] | None
    ) -> InboxPage:
        statement = select(inbox_items).where(inbox_items.c.workspace_id == workspace_id)
        position = tuple_(inbox_items.c.created_at, inbox_items.c.id)
        if after is not None:
            statement = statement.where(position < tuple_(literal(after[0]), literal(after[1])))
        statement = statement.order_by(inbox_items.c.created_at.desc(), inbox_items.c.id.desc())
        with self.engine.connect() as connection:
            rows = connection.execute(statement.limit(limit + 1)).mappings().all()
        items = [read_item(row) for row in rows[:limit]]
        return InboxPage(
            items=items, next_cursor=encode_cursor(items[-1]) if len(rows) > limit else None
        )

    def change(
        self, workspace_id: UUID, item_id: UUID, version: int, body: str, kind: InboxKind | None
    ) -> InboxItem:
        scope = (inbox_items.c.workspace_id == workspace_id, inbox_items.c.id == item_id)
        with self.engine.begin() as connection:
            if kind is None:
                current = connection.execute(
                    select(inbox_items.c.kind).where(*scope, inbox_items.c.version == version)
                ).scalar_one_or_none()
                if current is not None:
                    kind = current
            if kind == "link":
                validate_link(body)
            row = (
                connection.execute(
                    update(inbox_items)
                    .where(*scope, inbox_items.c.version == version)
                    .values(
                        body=body,
                        kind=kind if kind is not None else inbox_items.c.kind,
                        version=inbox_items.c.version + 1,
                        updated_at=func.greatest(inbox_items.c.updated_at, datetime.now(UTC)),
                    )
                    .returning(inbox_items)
                )
                .mappings()
                .one_or_none()
            )
            if row is not None:
                return read_item(row)
            if (
                connection.execute(select(inbox_items.c.id).where(*scope)).scalar_one_or_none()
                is None
            ):
                raise InboxNotFound
            raise VersionConflict
