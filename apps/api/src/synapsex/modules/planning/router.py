import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Response
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from synapsex.api_contract import ApiProblem, problem_responses
from synapsex.identity.router import (
    CsrfHeader,
    OriginHeader,
    SessionCookie,
    require_csrf,
    require_origin,
    require_session,
)
from synapsex.identity.service import IdentityService

from .inbox import (
    IdempotencyConflict,
    InboxItem,
    InboxNotFound,
    InboxPage,
    InboxService,
    VersionConflict,
    decode_cursor,
)

PageLimit = Annotated[int, Query(ge=1, le=100)]
PageCursor = Annotated[str | None, Query(max_length=180)]
IdempotencyKey = Annotated[UUID, Header(alias="Idempotency-Key")]
IfMatch = Annotated[str | None, Header(alias="If-Match", max_length=32)]
VersionTag = re.compile(r'"([1-9][0-9]{0,18})"')
MAX_DATABASE_VERSION = 2**63 - 1
EDIT_ROLES = {"owner", "admin", "member"}
VERSION_HEADERS = {
    "ETag": {
        "description": "Сильный ETag версии записи для следующего If-Match",
        "schema": {"type": "string", "example": '"1"'},
    }
}


class InboxInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]

    @field_validator("body")
    @classmethod
    def reject_null(cls, body: str) -> str:
        if "\x00" in body:
            raise ValueError("Text cannot contain a null character")
        return body


def read_version_tag(value: str | None) -> int:
    if value is None:
        raise ApiProblem(428, "if_match_required", "Укажите версию записи в If-Match")
    match = VersionTag.fullmatch(value)
    if match is None or int(match[1]) > MAX_DATABASE_VERSION:
        raise ApiProblem(400, "invalid_if_match", "Ожидается одна версия записи в кавычках")
    return int(match[1])


def with_version(response: Response, item: InboxItem) -> InboxItem:
    response.headers["ETag"] = f'"{item.version}"'
    response.headers["Cache-Control"] = "no-store"
    return item


def missing_item() -> ApiProblem:
    return ApiProblem(404, "inbox_item_not_found", "Запись не найдена")


def inbox_router(
    identity: IdentityService | None, inbox: InboxService | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}/inbox",
        tags=["inbox"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def authorize(
        workspace_id: UUID,
        cookie: str | None,
        mutation: tuple[str | None, str | None] | None = None,
    ) -> tuple[InboxService, UUID]:
        token, user = require_session(identity, cookie)
        if identity is None or inbox is None:
            raise ApiProblem(503, "inbox_unavailable", "Входящие недоступны")
        if mutation is not None:
            require_origin(mutation[0], origin)
            require_csrf(token, mutation[1])
        membership = identity.visible_workspaces(user.user_id, workspace_id=workspace_id)
        if not membership:
            raise ApiProblem(404, "workspace_not_found", "Рабочее пространство не найдено")
        if mutation is not None and membership[0].role not in EDIT_ROLES:
            raise ApiProblem(403, "workspace_read_only", "У вас нет права изменять входящие")
        return inbox, user.user_id

    @router.get("", operation_id="list_inbox_items", responses=problem_responses(400))
    def list_items(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        limit: PageLimit = 25,
        cursor: PageCursor = None,
    ) -> InboxPage:
        service, _ = authorize(workspace_id, cookie)
        try:
            after = decode_cursor(cursor, workspace_id) if cursor is not None else None
        except ValueError as error:
            raise ApiProblem(400, "invalid_cursor", "Недействительный курсор списка") from error
        response.headers["Cache-Control"] = "no-store"
        return service.list(workspace_id, limit, after)

    @router.post(
        "",
        operation_id="create_inbox_item",
        status_code=201,
        responses={
            **problem_responses(409),
            201: {
                "headers": {
                    **VERSION_HEADERS,
                    "Location": {
                        "description": "Относительный URL созданной записи",
                        "schema": {"type": "string"},
                    },
                },
            },
        },
    )
    def create_item(
        workspace_id: UUID,
        payload: InboxInput,
        response: Response,
        idempotency_key: IdempotencyKey,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> InboxItem:
        service, user_id = authorize(workspace_id, cookie, (request_origin, csrf))
        try:
            item = service.create(workspace_id, user_id, idempotency_key, payload.body)
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот ключ уже использован для другого текста"
            ) from error
        response.headers["Location"] = f"/api/v1/workspaces/{workspace_id}/inbox/{item.id}"
        return with_version(response, item)

    @router.get(
        "/{item_id}", operation_id="get_inbox_item", responses={200: {"headers": VERSION_HEADERS}}
    )
    def get_item(
        workspace_id: UUID,
        item_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
    ) -> InboxItem:
        service, _ = authorize(workspace_id, cookie)
        try:
            return with_version(response, service.get(workspace_id, item_id))
        except InboxNotFound as error:
            raise missing_item() from error

    @router.patch(
        "/{item_id}",
        operation_id="update_inbox_item",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def update_item(
        workspace_id: UUID,
        item_id: UUID,
        payload: InboxInput,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> InboxItem:
        service, _ = authorize(workspace_id, cookie, (request_origin, csrf))
        try:
            item = service.change(workspace_id, item_id, read_version_tag(if_match), payload.body)
        except InboxNotFound as error:
            raise missing_item() from error
        except VersionConflict as error:
            raise ApiProblem(
                409, "version_conflict", "Запись уже изменилась. Загрузите текущую версию"
            ) from error
        return with_version(response, item)

    return router
