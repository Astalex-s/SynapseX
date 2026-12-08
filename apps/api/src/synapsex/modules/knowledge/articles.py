from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import (
    BigInteger,
    Column,
    Engine,
    ForeignKey,
    ForeignKeyConstraint,
    Table,
    Text,
    Uuid,
    and_,
    func,
    literal_column,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import ARRAY, insert

from synapsex.identity.schema import metadata
from synapsex.modules.planning.inbox import IdempotencyConflict, VersionConflict

Category = Literal[
    "identity",
    "stack",
    "portfolio",
    "platform",
    "client_type",
    "proposal_rule",
    "anti_pattern",
    "template",
    "custom",
]
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]

items = Table(
    "knowledge_items",
    metadata,
    Column("workspace_id", Uuid, ForeignKey("workspaces.id"), primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("version", BigInteger, nullable=False),
    Column("creation_digest", Text, nullable=False),
)
versions = Table(
    "knowledge_versions",
    metadata,
    Column("workspace_id", Uuid, primary_key=True),
    Column("item_id", Uuid, primary_key=True),
    Column("version", BigInteger, primary_key=True),
    Column("title", Text, nullable=False),
    Column("body", Text, nullable=False),
    Column("category", Text, nullable=False),
    Column("tags", ARRAY(Text), nullable=False),
    ForeignKeyConstraint(
        ["workspace_id", "item_id"],
        ["knowledge_items.workspace_id", "knowledge_items.id"],
        name="fk_knowledge_version_item",
    ),
)
item = items.c
revision = versions.c
current = items.join(
    versions,
    and_(
        item.workspace_id == revision.workspace_id,
        item.id == revision.item_id,
        item.version == revision.version,
    ),
)


class ArticleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: NonBlank
    body: str = Field(max_length=50_000)
    category: Category
    tags: list[Tag] = Field(default_factory=list, max_length=10)

    @field_validator("title", "body")
    @classmethod
    def reject_null(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Текст содержит недопустимый символ")
        return value

    @field_validator("tags")
    @classmethod
    def normalize_tags(cls, values: list[str]) -> list[str]:
        if any("\x00" in tag or "," in tag for tag in values):
            raise ValueError("Проверьте теги")
        return sorted({tag.lower() for tag in values})


class ArticleSummary(BaseModel):
    id: UUID
    title: str
    category: Category
    tags: list[str]
    version: int


class Article(ArticleSummary):
    body: str


class ArticlePage(BaseModel):
    items: list[ArticleSummary]
    next_cursor: UUID | None


class ArticleHistory(BaseModel):
    items: list[Article]
    next_cursor: int | None


class ArticleNotFound(Exception):
    pass


class Articles:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def list(
        self, scope: UUID, category: Category | None, query: str, after: UUID | None, limit: int
    ) -> ArticlePage:
        statement = (
            select(item.id, revision.title, revision.category, revision.tags, revision.version)
            .select_from(current)
            .where(item.workspace_id == scope)
        )
        if category is not None:
            statement = statement.where(revision.category == category)
        if query:
            # Search current versions using PostgreSQL's plain-text query parser.
            searchable = func.concat_ws(
                " ", revision.title, revision.body, func.array_to_string(revision.tags, " ")
            )
            config = literal_column("'simple'", Text())
            statement = statement.where(
                func.to_tsvector(config, searchable).op("@@")(func.plainto_tsquery(config, query))
            )
        if after is not None:
            statement = statement.where(item.id < after)
        with self.engine.connect() as connection:
            rows = (
                connection.execute(statement.order_by(item.id.desc()).limit(limit + 1))
                .mappings()
                .all()
            )
        return ArticlePage(
            items=[ArticleSummary.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].id if len(rows) > limit else None,
        )

    def get(self, scope: UUID, key: UUID) -> Article:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    select(item.id, versions)
                    .select_from(current)
                    .where(item.workspace_id == scope, item.id == key)
                )
                .mappings()
                .one_or_none()
            )
        if row is None:
            raise ArticleNotFound
        return Article.model_validate(row)

    def history(self, scope: UUID, key: UUID, after: int, limit: int) -> ArticleHistory:
        with self.engine.connect() as connection:
            head = connection.scalar(
                select(item.version).where(item.workspace_id == scope, item.id == key)
            )
            if head is None:
                raise ArticleNotFound
            query = select(revision.item_id.label("id"), versions).where(
                revision.workspace_id == scope,
                revision.item_id == key,
                revision.version < after if after else revision.version <= head,
            )
            rows = (
                connection.execute(query.order_by(revision.version.desc()).limit(limit + 1))
                .mappings()
                .all()
            )
        return ArticleHistory(
            items=[Article.model_validate(row) for row in rows[:limit]],
            next_cursor=rows[limit - 1].version if len(rows) > limit else None,
        )

    def create(self, scope: UUID, key: UUID, payload: ArticleInput) -> Article:
        digest = sha256(payload.model_dump_json().encode()).hexdigest()
        with self.engine.begin() as connection:
            created = connection.scalar(
                insert(items)
                .values(
                    workspace_id=scope,
                    id=key,
                    version=1,
                    creation_digest=digest,
                )
                .on_conflict_do_nothing()
                .returning(item.id)
            )
            if created is not None:
                connection.execute(
                    insert(versions).values(
                        workspace_id=scope,
                        item_id=key,
                        version=1,
                        **payload.model_dump(),
                    )
                )
                return Article(id=key, version=1, **payload.model_dump())
            stored = connection.scalar(
                select(item.creation_digest).where(item.workspace_id == scope, item.id == key)
            )
            if digest != stored:
                raise IdempotencyConflict
        return self.get(scope, key)

    def change(self, scope: UUID, key: UUID, version: int, payload: ArticleInput) -> Article:
        conditions = (item.workspace_id == scope, item.id == key)
        with self.engine.begin() as connection:
            # Advancing the head and inserting the immutable snapshot commit together.
            next_version = connection.scalar(
                update(items)
                .where(*conditions, item.version == version)
                .values(version=item.version + 1)
                .returning(item.version)
            )
            if next_version is None:
                if connection.scalar(select(item.id).where(*conditions)) is None:
                    raise ArticleNotFound
                raise VersionConflict
            connection.execute(
                insert(versions).values(
                    workspace_id=scope,
                    item_id=key,
                    version=next_version,
                    **payload.model_dump(),
                )
            )
        return Article(id=key, version=next_version, **payload.model_dump())
