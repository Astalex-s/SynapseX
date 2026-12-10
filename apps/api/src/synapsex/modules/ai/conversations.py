from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import (
    BigInteger,
    Column,
    Engine,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Table,
    Text,
    Uuid,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import insert

from synapsex.identity.schema import metadata
from synapsex.modules.planning.inbox import IdempotencyConflict

conversations = Table(
    "conversations",
    metadata,
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
    Column("actor_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("title", Text, nullable=False),
)
messages = Table(
    "conversation_messages",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("actor_id", Uuid, primary_key=True),
    Column("conversation_id", Uuid, primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("position", BigInteger, Identity(always=True), nullable=False),
    Column("body", Text, nullable=False),
    ForeignKeyConstraint(
        ["workspace_id", "actor_id", "conversation_id"],
        ["conversations.workspace_id", "conversations.actor_id", "conversations.id"],
        name="fk_message_conversation",
    ),
    Index(
        "ix_conversation_message_position",
        "workspace_id",
        "actor_id",
        "conversation_id",
        "position",
        unique=True,
    ),
)


class ConversationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=160, pattern=r"^[^\x00]+$"
        ),
    ]


class MessageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: str = Field(min_length=1, max_length=8000)

    @field_validator("body")
    @classmethod
    def validate_body(cls, body: str) -> str:
        if not body.strip() or "\x00" in body:
            raise ValueError("Введите текст сообщения")
        return body


class Conversation(ConversationInput):
    model_config = ConfigDict(extra="ignore")
    id: UUID


class ChatMessage(MessageInput):
    model_config = ConfigDict(extra="ignore")
    id: UUID
    position: int


class ConversationPage(BaseModel):
    items: list[Conversation]
    next_cursor: UUID | None


class MessagePage(BaseModel):
    items: list[ChatMessage]
    next_cursor: int | None


class ConversationNotFound(Exception):
    pass


class Conversations:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def list(self, scope: UUID, actor: UUID, after: UUID | None, limit: int) -> ConversationPage:
        c = conversations.c
        query = select(conversations).where(c.workspace_id == scope, c.actor_id == actor)
        if after is not None:
            query = query.where(c.id < after)
        with self.engine.connect() as db:
            rows = db.execute(query.order_by(c.id.desc()).limit(limit + 1)).mappings().all()
        return ConversationPage(
            items=[Conversation.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        )

    def create(self, scope: UUID, actor: UUID, key: UUID, title: str) -> Conversation:
        c = conversations.c
        with self.engine.begin() as db:
            row = (
                db.execute(
                    insert(conversations)
                    .values(workspace_id=scope, actor_id=actor, id=key, title=title)
                    .on_conflict_do_nothing()
                    .returning(conversations)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                row = (
                    db.execute(
                        select(conversations).where(
                            c.workspace_id == scope, c.actor_id == actor, c.id == key
                        )
                    )
                    .mappings()
                    .one()
                )
                if row.title != title:
                    raise IdempotencyConflict
        return Conversation.model_validate(row)

    def history(
        self, scope: UUID, actor: UUID, key: UUID, before: int | None, limit: int
    ) -> MessagePage:
        c, m = conversations.c, messages.c
        query = select(messages).where(
            m.workspace_id == scope, m.actor_id == actor, m.conversation_id == key
        )
        if before is not None:
            query = query.where(m.position < before)
        with self.engine.connect() as db:
            if (
                db.scalar(
                    select(c.id).where(c.workspace_id == scope, c.actor_id == actor, c.id == key)
                )
                is None
            ):
                raise ConversationNotFound
            rows = db.execute(query.order_by(m.position.desc()).limit(limit + 1)).mappings().all()
        return MessagePage(
            items=[ChatMessage.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].position if len(rows) > limit else None,
        )

    def append(self, scope: UUID, actor: UUID, key: UUID, request: UUID, body: str) -> ChatMessage:
        c, m = conversations.c, messages.c
        with self.engine.begin() as db:
            # Serialize appends per conversation so message positions follow commit order.
            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:token, 0))"),
                {"token": f"synapsex:conversation:{scope}:{actor}:{key}"},
            )
            if (
                db.scalar(
                    select(c.id).where(c.workspace_id == scope, c.actor_id == actor, c.id == key)
                )
                is None
            ):
                raise ConversationNotFound
            row = (
                db.execute(
                    insert(messages)
                    .values(
                        workspace_id=scope,
                        actor_id=actor,
                        conversation_id=key,
                        id=request,
                        body=body,
                    )
                    .on_conflict_do_nothing()
                    .returning(messages)
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                row = (
                    db.execute(
                        select(messages).where(
                            m.workspace_id == scope,
                            m.actor_id == actor,
                            m.conversation_id == key,
                            m.id == request,
                        )
                    )
                    .mappings()
                    .one()
                )
                if row.body != body:
                    raise IdempotencyConflict
        return ChatMessage.model_validate(row)
