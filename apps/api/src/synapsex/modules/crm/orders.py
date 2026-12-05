from hashlib import sha256
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from sqlalchemy import ColumnElement, Connection, Engine, func, literal, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert

from synapsex.api_contract import MoneyAmount, UtcDateTime
from synapsex.modules.planning.inbox import IdempotencyConflict, VersionConflict, validate_link

from .schema import order_status_history, orders

OrderStatus = Literal[
    "new",
    "responded",
    "waiting",
    "in_progress",
    "awaiting_payment",
    "completed",
    "rejected",
    "archived",
]
PositiveAmount = Annotated[MoneyAmount, Field(ge=0)]


class OrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    platform: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    description: str = Field(default="", max_length=50_000)
    source_url: str | None = Field(default=None, max_length=2048)
    response_text: str = Field(default="", max_length=20_000)
    comment: str = Field(default="", max_length=20_000)
    source_at: UtcDateTime | None = None
    quoted_amount: PositiveAmount | None = None
    commission: PositiveAmount | None = None
    tax: PositiveAmount | None = None
    currency: Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")] = "RUB"
    status: OrderStatus = "new"

    @field_validator("title", "platform", "description", "response_text", "comment")
    @classmethod
    def reject_null(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Текст содержит недопустимый символ")
        return value

    @field_validator("source_url")
    @classmethod
    def link(cls, value: str | None) -> str | None:
        return validate_link(value) if value is not None else None


class Order(OrderInput):
    model_config = ConfigDict(extra="ignore")
    id: UUID
    version: int
    created_at: UtcDateTime
    updated_at: UtcDateTime


class OrderSummary(BaseModel):
    id: UUID
    title: str
    platform: str
    status: OrderStatus
    source_at: UtcDateTime | None
    created_at: UtcDateTime
    quoted_amount: MoneyAmount | None
    currency: str


class OrderPage(BaseModel):
    items: list[OrderSummary]
    next_cursor: UUID | None


class StatusEntry(BaseModel):
    version: int
    previous_status: OrderStatus | None
    status: OrderStatus
    changed_at: UtcDateTime


class OrderHistory(BaseModel):
    items: list[StatusEntry]
    next_cursor: int | None


class OrderNotFound(Exception):
    pass


class InvalidOrderCursor(Exception):
    pass


order = orders.c
entry = order_status_history.c


def record_status(
    connection: Connection, scope: UUID, actor: UUID, current: Order, previous: OrderStatus | None
) -> None:
    connection.execute(
        insert(order_status_history).values(
            workspace_id=scope,
            actor_id=actor,
            order_id=current.id,
            version=current.version,
            previous_status=previous,
            status=current.status,
            changed_at=current.updated_at,
        )
    )


def insert_order(
    connection: Connection, scope: UUID, actor: UUID, key: UUID, payload: OrderInput
) -> tuple[Order, bool]:
    digest = sha256(payload.model_dump_json().encode()).hexdigest()
    stamp = connection.execute(select(func.clock_timestamp())).scalar_one()
    row = (
        connection.execute(
            insert(orders)
            .values(
                **payload.model_dump(),
                workspace_id=scope,
                id=key,
                creation_digest=digest,
                version=1,
                created_at=stamp,
                updated_at=stamp,
            )
            .on_conflict_do_nothing(index_elements=[order.workspace_id, order.id])
            .returning(orders)
        )
        .mappings()
        .one_or_none()
    )
    if row is not None:
        created = Order.model_validate(dict(row))
        record_status(connection, scope, actor, created, None)
        return created, True
    row = (
        connection.execute(select(orders).where(order.workspace_id == scope, order.id == key))
        .mappings()
        .one()
    )
    if row["creation_digest"] != digest:
        raise IdempotencyConflict
    return Order.model_validate(dict(row)), False


def order_filters(
    scope: UUID, search: str, status: OrderStatus | None, platform: str
) -> list[ColumnElement[bool]]:
    conditions = [order.workspace_id == scope]
    if search:
        conditions.append(
            or_(
                order.title.icontains(search, autoescape=True),
                order.description.icontains(search, autoescape=True),
            )
        )
    if status:
        conditions.append(order.status == status)
    if platform:
        conditions.append(order.platform == platform)
    return conditions


class OrderService:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def create(self, scope: UUID, actor: UUID, key: UUID, payload: OrderInput) -> Order:
        with self.engine.begin() as connection:
            created, _ = insert_order(connection, scope, actor, key, payload)
            return created

    def import_batch(self, scope: UUID, actor: UUID, records: list[tuple[UUID, OrderInput]]) -> int:
        with self.engine.begin() as connection:
            return sum(
                insert_order(connection, scope, actor, key, data)[1] for key, data in records
            )

    def export_rows(
        self,
        scope: UUID,
        search: str,
        status: OrderStatus | None,
        platform: str,
        limit: int,
    ) -> list[Order]:
        filters = order_filters(scope, search, status, platform)
        with self.engine.connect() as connection:
            rows = (
                connection.execute(
                    select(orders)
                    .where(*filters)
                    .order_by(
                        order.created_at.desc(),
                        order.id.desc(),
                    )
                    .limit(limit)
                )
                .mappings()
                .all()
            )
        return [Order.model_validate(dict(row)) for row in rows]

    def get(self, scope: UUID, key: UUID) -> Order:
        with self.engine.connect() as connection:
            row = (
                connection.execute(
                    select(orders).where(
                        order.workspace_id == scope,
                        order.id == key,
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None:
                raise OrderNotFound
            return Order.model_validate(dict(row))

    def change(
        self, scope: UUID, actor: UUID, key: UUID, version: int, payload: OrderInput
    ) -> Order:
        owned = (order.workspace_id == scope, order.id == key)
        with self.engine.begin() as connection:
            previous = (
                connection.execute(select(orders).where(*owned).with_for_update())
                .mappings()
                .one_or_none()
            )
            if previous is None:
                raise OrderNotFound
            current = Order.model_validate(dict(previous))
            if current.version != version:
                raise VersionConflict
            fields = payload.model_dump()
            if fields == current.model_dump(include=set(fields)):
                return current
            row = (
                connection.execute(
                    update(orders)
                    .where(*owned)
                    .values(
                        **fields,
                        version=order.version + 1,
                        updated_at=func.clock_timestamp(),
                    )
                    .returning(orders)
                )
                .mappings()
                .one()
            )
            changed = Order.model_validate(dict(row))
            if changed.status != current.status:
                record_status(connection, scope, actor, changed, current.status)
            return changed

    def list(
        self,
        scope: UUID,
        search: str,
        status: OrderStatus | None,
        platform: str,
        after: UUID | None,
        limit: int,
    ) -> OrderPage:
        conditions = order_filters(scope, search, status, platform)
        query = select(
            order.id,
            order.title,
            order.platform,
            order.status,
            order.source_at,
            order.created_at,
            order.quoted_amount,
            order.currency,
        ).where(*conditions)
        with self.engine.connect() as connection:
            if after is not None:
                anchor = connection.execute(
                    select(order.created_at).where(*conditions, order.id == after)
                ).scalar_one_or_none()
                if anchor is None:
                    raise InvalidOrderCursor
                query = query.where(
                    tuple_(order.created_at, order.id) < tuple_(literal(anchor), literal(after))
                )
            rows = (
                connection.execute(
                    query.order_by(order.created_at.desc(), order.id.desc()).limit(limit + 1)
                )
                .mappings()
                .all()
            )
        return OrderPage(
            items=[OrderSummary.model_validate(dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
        )

    def history(self, scope: UUID, key: UUID, after: int | None, limit: int) -> OrderHistory:
        with self.engine.connect() as connection:
            exists = connection.execute(
                select(order.id).where(
                    order.workspace_id == scope,
                    order.id == key,
                )
            ).scalar_one_or_none()
            if exists is None:
                raise OrderNotFound
            query = select(order_status_history).where(
                entry.workspace_id == scope, entry.order_id == key
            )
            if after is not None:
                query = query.where(entry.version < after)
            rows = (
                connection.execute(query.order_by(entry.version.desc()).limit(limit + 1))
                .mappings()
                .all()
            )
        return OrderHistory(
            items=[StatusEntry.model_validate(dict(row)) for row in rows[:limit]],
            next_cursor=rows[limit - 1]["version"] if len(rows) > limit else None,
        )
