from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from synapsex.api_contract import ApiProblem, problem_responses
from synapsex.identity.router import CsrfHeader, OriginHeader, SessionCookie
from synapsex.identity.service import IdentityService
from synapsex.modules.planning.inbox import IdempotencyConflict, VersionConflict
from synapsex.modules.planning.router import (
    MAX_DATABASE_VERSION,
    VERSION_HEADERS,
    IdempotencyKey,
    IfMatch,
    PageLimit,
    authorize_workspace,
    read_version_tag,
)

from .clients import (
    Client,
    ClientInput,
    ClientKind,
    ClientNote,
    ClientNotFound,
    ClientService,
    ClientsPage,
    NoteInput,
    NotesPage,
)
from .order_workbooks import (
    MAX_FILE_BYTES,
    MAX_ROWS,
    XLSX_MIME,
    OrderImportPreview,
    OrderImportResult,
    ParsedOrders,
    WorkbookError,
    export_workbook,
    parse_workbook,
)
from .orders import (
    InvalidOrderCursor,
    Order,
    OrderHistory,
    OrderInput,
    OrderNotFound,
    OrderPage,
    OrderService,
    OrderStatus,
)

XLSX_BODY = {
    "requestBody": {
        "required": True,
        "content": {
            XLSX_MIME: {"schema": {"type": "string", "format": "binary"}},
        },
    }
}


async def read_orders_file(request: Request) -> ParsedOrders:
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != XLSX_MIME:
        raise ApiProblem(415, "invalid_excel_format", "Выберите файл .xlsx")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_FILE_BYTES:
            raise ApiProblem(413, "excel_too_large", "Размер файла должен быть до 1 МБ")
        data.extend(chunk)
    try:
        return await run_in_threadpool(parse_workbook, bytes(data))
    except WorkbookError as error:
        raise ApiProblem(422, "invalid_excel", str(error)) from error


def versioned[T: Order | Client](response: Response, record: T) -> T:
    response.headers["ETag"] = f'"{record.version}"'
    response.headers["Cache-Control"] = "no-store"
    return record


def missing_order() -> ApiProblem:
    return ApiProblem(404, "order_not_found", "Заказ не найден")


def order_router(
    identity: IdentityService | None, orders: OrderService | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}/orders",
        tags=["orders"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def service() -> OrderService:
        if orders is None:
            raise ApiProblem(503, "orders_unavailable", "Реестр заказов недоступен")
        return orders

    @router.get(
        "/export",
        operation_id="export_orders_xlsx",
        responses={
            200: {"content": {XLSX_MIME: {"schema": {"type": "string", "format": "binary"}}}}
        },
        response_class=Response,
    )
    def export_orders(
        workspace_id: UUID,
        cookie: SessionCookie = None,
        search: Annotated[str, Query(max_length=100)] = "",
        platform: Annotated[str, Query(max_length=80)] = "",
        status: OrderStatus | None = None,
        template: bool = False,
    ) -> Response:
        authorize_workspace(identity, workspace_id, cookie, origin)
        rows = (
            []
            if template
            else service().export_rows(
                workspace_id,
                search.strip(),
                status,
                platform.strip(),
                MAX_ROWS + 1,
            )
        )
        if len(rows) > MAX_ROWS:
            raise ApiProblem(
                422, "excel_limit", f"Уточните фильтры. Один файл содержит до {MAX_ROWS} заказов"
            )
        try:
            data = export_workbook(rows)
        except WorkbookError as error:
            raise ApiProblem(422, "excel_export_failed", str(error)) from error
        filename = "synapsex-orders-template.xlsx" if template else "synapsex-orders.xlsx"
        return Response(
            data,
            media_type=XLSX_MIME,
            headers={
                "Cache-Control": "no-store",
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    @router.post(
        "/import/preview",
        operation_id="preview_orders_xlsx",
        openapi_extra=XLSX_BODY,
        responses=problem_responses(413, 415),
    )
    async def preview_orders(
        workspace_id: UUID,
        request: Request,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> OrderImportPreview:
        await run_in_threadpool(
            authorize_workspace, identity, workspace_id, cookie, origin, (request_origin, csrf)
        )
        parsed = await read_orders_file(request)
        response.headers["Cache-Control"] = "no-store"
        return parsed.preview

    @router.post(
        "/import",
        operation_id="import_orders_xlsx",
        openapi_extra=XLSX_BODY,
        responses=problem_responses(409, 413, 415),
    )
    async def import_orders(
        workspace_id: UUID,
        request: Request,
        response: Response,
        fingerprint: Annotated[str, Query(pattern=r"^[a-f0-9]{64}$")],
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> OrderImportResult:
        actor = await run_in_threadpool(
            authorize_workspace, identity, workspace_id, cookie, origin, (request_origin, csrf)
        )
        parsed = await read_orders_file(request)
        if fingerprint != parsed.preview.fingerprint:
            raise ApiProblem(409, "excel_changed", "Файл изменился. Повторите предпросмотр")
        if not parsed.records or any(row.errors for row in parsed.preview.rows):
            raise ApiProblem(
                422, "excel_invalid_rows", "Исправьте ошибки и проверьте файл повторно"
            )
        try:
            created = await run_in_threadpool(
                service().import_batch, workspace_id, actor, parsed.records
            )
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "excel_order_conflict", "Идентификатор импортируемого заказа уже занят"
            ) from error
        response.headers["Cache-Control"] = "no-store"
        return OrderImportResult(created=created, skipped=len(parsed.records) - created)

    @router.get("", operation_id="list_orders", responses=problem_responses(400))
    def list_orders(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        search: Annotated[str, Query(max_length=100)] = "",
        platform: Annotated[str, Query(max_length=80)] = "",
        status: OrderStatus | None = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> OrderPage:
        authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            page = service().list(
                workspace_id, search.strip(), status, platform.strip(), after, limit
            )
        except InvalidOrderCursor as error:
            raise ApiProblem(400, "order_cursor_expired", "Обновите список заказов") from error
        response.headers["Cache-Control"] = "no-store"
        return page

    @router.post(
        "",
        operation_id="create_order",
        status_code=201,
        responses={**problem_responses(409), 201: {"headers": VERSION_HEADERS}},
    )
    def create_order(
        workspace_id: UUID,
        payload: OrderInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Order:
        actor = authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            created = service().create(workspace_id, actor, key, payload)
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже создал другой заказ"
            ) from error
        return versioned(response, created)

    @router.get(
        "/{order_id}", operation_id="get_order", responses={200: {"headers": VERSION_HEADERS}}
    )
    def get_order(
        workspace_id: UUID,
        order_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
    ) -> Order:
        authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            return versioned(response, service().get(workspace_id, order_id))
        except OrderNotFound as error:
            raise missing_order() from error

    @router.patch(
        "/{order_id}",
        operation_id="update_order",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def update_order(
        workspace_id: UUID,
        order_id: UUID,
        payload: OrderInput,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Order:
        actor = authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            changed = service().change(
                workspace_id, actor, order_id, read_version_tag(if_match), payload
            )
        except OrderNotFound as error:
            raise missing_order() from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Заказ уже изменился") from error
        return versioned(response, changed)

    @router.get("/{order_id}/history", operation_id="list_order_status_history")
    def order_history(
        workspace_id: UUID,
        order_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: Annotated[int | None, Query(ge=1, le=MAX_DATABASE_VERSION)] = None,
        limit: PageLimit = 25,
    ) -> OrderHistory:
        authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            page = service().history(workspace_id, order_id, after, limit)
        except OrderNotFound as error:
            raise missing_order() from error
        response.headers["Cache-Control"] = "no-store"
        return page

    return router


def client_router(
    identity: IdentityService | None, clients: ClientService | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}/clients",
        tags=["clients"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def service() -> ClientService:
        if clients is None:
            raise ApiProblem(503, "clients_unavailable", "Карточки недоступны")
        return clients

    def missing() -> ApiProblem:
        return ApiProblem(404, "client_not_found", "Карточка не найдена")

    @router.get("", operation_id="list_clients")
    def list_clients(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        kind: ClientKind | None = None,
        search: Annotated[str, Query(max_length=100)] = "",
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> ClientsPage:
        authorize_workspace(identity, workspace_id, cookie, origin)
        response.headers["Cache-Control"] = "no-store"
        return service().list(workspace_id, kind, search.strip(), after, limit)

    @router.get("/{client_id}", operation_id="get_client")
    def get_client(
        workspace_id: UUID, client_id: UUID, response: Response, cookie: SessionCookie = None
    ) -> Client:
        authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            return versioned(response, service().get(workspace_id, client_id))
        except ClientNotFound as error:
            raise missing() from error

    @router.post(
        "",
        operation_id="create_client",
        status_code=201,
        responses={**problem_responses(409), 201: {"headers": VERSION_HEADERS}},
    )
    def create_client(
        workspace_id: UUID,
        payload: ClientInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Client:
        authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            return versioned(response, service().save(workspace_id, key, payload))
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже создал другую карточку"
            ) from error

    @router.patch(
        "/{client_id}",
        operation_id="update_client",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def update_client(
        workspace_id: UUID,
        client_id: UUID,
        payload: ClientInput,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Client:
        authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            return versioned(
                response,
                service().save(workspace_id, client_id, payload, read_version_tag(if_match)),
            )
        except ClientNotFound as error:
            raise missing() from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Карточка уже изменилась") from error

    @router.get("/{client_id}/notes", operation_id="list_client_notes")
    def list_notes(
        workspace_id: UUID,
        client_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> NotesPage:
        authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            page = service().notes(workspace_id, client_id, after, limit)
        except ClientNotFound as error:
            raise missing() from error
        response.headers["Cache-Control"] = "no-store"
        return page

    @router.post(
        "/{client_id}/notes",
        operation_id="create_client_note",
        status_code=201,
        responses=problem_responses(409),
    )
    def add_note(
        workspace_id: UUID,
        client_id: UUID,
        payload: NoteInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> ClientNote:
        actor = authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            result = service().add_note(workspace_id, client_id, actor, key, payload)
        except ClientNotFound as error:
            raise missing() from error
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже создал другую запись"
            ) from error
        response.headers["Cache-Control"] = "no-store"
        return result

    return router
