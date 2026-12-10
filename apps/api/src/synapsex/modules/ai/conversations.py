from typing import Annotated
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    ColumnElement,
    Engine,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Table,
    Text,
    Uuid,
    or_,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import insert

from synapsex.identity.schema import metadata
from synapsex.modules.crm.schema import orders
from synapsex.modules.planning.inbox import IdempotencyConflict
from synapsex.modules.projects.access import project_access
from synapsex.modules.projects.schema import projects

conversations = Table(
    "conversations",
    metadata,
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
    Column("actor_id", Uuid, ForeignKey("users.id"), primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("title", Text, nullable=False),
    Column("order_id", Uuid),
    Column("project_id", Uuid),
    CheckConstraint("order_id IS NULL OR project_id IS NULL", name="conversation_single_context"),
    ForeignKeyConstraint(
        ["workspace_id", "order_id"],
        ["orders.workspace_id", "orders.id"],
        name="fk_conversation_order",
    ),
    ForeignKeyConstraint(
        ["workspace_id", "project_id"],
        ["projects.workspace_id", "projects.id"],
        name="fk_conversation_project",
    ),
    Index("ix_conversation_context", "workspace_id", "actor_id", "order_id", "project_id", "id"),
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


class ConversationContext(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: UUID | None = None
    project_id: UUID | None = None

    @model_validator(mode="after")
    def single_target(self) -> "ConversationContext":
        if self.order_id is not None and self.project_id is not None:
            raise ValueError("Укажите заказ или проект")
        return self


class ConversationInput(ConversationContext):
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


class ConversationContextNotFound(Exception):
    pass


def order_visible(scope: UUID, order_id: UUID | ColumnElement[UUID]) -> ColumnElement[bool]:
    # Orders use workspace-wide access, as in the CRM order detail API.
    return (
        select(orders.c.id).where(orders.c.workspace_id == scope, orders.c.id == order_id).exists()
    )


def project_visible(
    scope: UUID, actor: UUID, project_id: UUID | ColumnElement[UUID]
) -> ColumnElement[bool]:
    return (
        select(projects.c.id)
        .where(project_access(scope, actor), projects.c.id == project_id)
        .exists()
    )


def context_visible(
    scope: UUID, actor: UUID, context: ConversationContext
) -> ColumnElement[bool] | None:
    if context.order_id is not None:
        return order_visible(scope, context.order_id)
    if context.project_id is not None:
        return project_visible(scope, actor, context.project_id)
    return None


def visible_conversation(scope: UUID, actor: UUID, key: UUID) -> ColumnElement[bool]:
    c = conversations.c
    return (
        select(c.id)
        .where(
            c.workspace_id == scope,
            c.actor_id == actor,
            c.id == key,
            or_(c.order_id.is_(None), order_visible(scope, c.order_id)),
            or_(c.project_id.is_(None), project_visible(scope, actor, c.project_id)),
        )
        .exists()
    )


class Conversations:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def list(
        self,
        scope: UUID,
        actor: UUID,
        after: UUID | None,
        limit: int,
        context: ConversationContext,
    ) -> ConversationPage:
        c = conversations.c
        query = select(conversations).where(
            c.workspace_id == scope,
            c.actor_id == actor,
            c.order_id == context.order_id,
            c.project_id == context.project_id,
        )
        access = context_visible(scope, actor, context)
        if access is not None:
            query = query.where(access)
        if after is not None:
            query = query.where(c.id < after)
        with self.engine.connect() as db:
            if access is not None and not db.scalar(select(access)):
                raise ConversationContextNotFound
            rows = db.execute(query.order_by(c.id.desc()).limit(limit + 1)).mappings().all()
        return ConversationPage(
            items=[Conversation.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        )

    def create(
        self, scope: UUID, actor: UUID, key: UUID, payload: ConversationInput
    ) -> Conversation:
        c = conversations.c
        access = context_visible(scope, actor, payload)
        with self.engine.begin() as db:
            if access is not None and not db.scalar(select(access)):
                raise ConversationContextNotFound
            row = (
                db.execute(
                    insert(conversations)
                    .values(
                        workspace_id=scope,
                        actor_id=actor,
                        id=key,
                        title=payload.title,
                        order_id=payload.order_id,
                        project_id=payload.project_id,
                    )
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
                # A retry cannot reassign a conversation to a different record.
                if (row.title, row.order_id, row.project_id) != (
                    payload.title,
                    payload.order_id,
                    payload.project_id,
                ):
                    raise IdempotencyConflict
        return Conversation.model_validate(row)

    def history(
        self, scope: UUID, actor: UUID, key: UUID, before: int | None, limit: int
    ) -> MessagePage:
        m = messages.c
        access = visible_conversation(scope, actor, key)
        query = select(messages).where(
            m.workspace_id == scope,
            m.actor_id == actor,
            m.conversation_id == key,
            access,
        )
        if before is not None:
            query = query.where(m.position < before)
        with self.engine.connect() as db:
            if not db.scalar(select(access)):
                raise ConversationNotFound
            rows = db.execute(query.order_by(m.position.desc()).limit(limit + 1)).mappings().all()
        return MessagePage(
            items=[ChatMessage.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].position if len(rows) > limit else None,
        )

    def append(self, scope: UUID, actor: UUID, key: UUID, request: UUID, body: str) -> ChatMessage:
        m = messages.c
        with self.engine.begin() as db:
            # Serialize appends per conversation so message positions follow commit order.
            db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:token, 0))"),
                {"token": f"synapsex:conversation:{scope}:{actor}:{key}"},
            )
            if not db.scalar(select(visible_conversation(scope, actor, key))):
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
