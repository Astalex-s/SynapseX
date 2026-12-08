from typing import Annotated
from urllib.parse import quote, unquote
from uuid import UUID

from fastapi import APIRouter, Header, Request, Response
from starlette.concurrency import run_in_threadpool

from synapsex.api_contract import ApiProblem, problem_responses
from synapsex.identity.router import CsrfHeader, OriginHeader, SessionCookie
from synapsex.identity.service import IdentityService
from synapsex.modules.planning.inbox import IdempotencyConflict
from synapsex.modules.planning.router import IdempotencyKey, PageLimit, authorize_workspace

from .inspection import MAX_FILE_BYTES, InvalidFile
from .quarantine import (
    FileIntegrityError,
    FileNotClean,
    FileNotFound,
    FilePage,
    Quarantine,
    QuarantinedFile,
)
from .scanner import ScanUnavailable


def files_router(
    identity: IdentityService | None, storage: Quarantine | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{scope}/files",
        tags=["files"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def service(response: Response) -> Quarantine:
        if storage is None:
            raise ApiProblem(503, "files_unavailable", "Хранилище файлов не настроено")
        response.headers["Cache-Control"] = "no-store"
        return storage

    @router.get("", operation_id="list_quarantined_files")
    def list_files(
        scope: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> FilePage:
        authorize_workspace(identity, scope, cookie, origin)
        return service(response).list(scope, after, limit)

    @router.post("/{file_id}/scan", operation_id="scan_file")
    def scan_file(
        scope: UUID,
        file_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> QuarantinedFile:
        authorize_workspace(identity, scope, cookie, origin, (request_origin, csrf))
        try:
            return service(response).scan(scope, file_id)
        except FileNotFound as error:
            raise ApiProblem(404, "file_not_found", "Файл не найден") from error
        except (ScanUnavailable, FileIntegrityError, OSError) as error:
            raise ApiProblem(503, "file_scan_unavailable", "Не удалось проверить файл") from error

    @router.get(
        "/{file_id}/content",
        operation_id="download_clean_file",
        response_class=Response,
        responses={
            **problem_responses(409),
            200: {
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
                }
            },
        },
    )
    def download_file(scope: UUID, file_id: UUID, cookie: SessionCookie = None) -> Response:
        authorize_workspace(identity, scope, cookie, origin)
        response = Response()
        try:
            record, data = service(response).download(scope, file_id)
        except FileNotFound as error:
            raise ApiProblem(404, "file_not_found", "Файл не найден") from error
        except FileNotClean as error:
            raise ApiProblem(409, "file_not_clean", "Файл недоступен для скачивания") from error
        except (FileIntegrityError, OSError) as error:
            raise ApiProblem(
                503, "file_content_unavailable", "Содержимое файла недоступно"
            ) from error
        encoded_name = quote(record.name, safe="")
        return Response(
            data,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @router.post(
        "",
        operation_id="quarantine_file",
        status_code=201,
        responses=problem_responses(409, 413, 415),
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}},
                },
            }
        },
    )
    async def upload(
        scope: UUID,
        file_name: Annotated[str, Header(alias="X-File-Name", min_length=1, max_length=720)],
        key: IdempotencyKey,
        request: Request,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> QuarantinedFile:
        await run_in_threadpool(
            authorize_workspace, identity, scope, cookie, origin, (request_origin, csrf)
        )
        target = service(response)
        if request.headers.get("content-type") != "application/octet-stream":
            raise ApiProblem(415, "invalid_upload_type", "Выберите файл для загрузки")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_FILE_BYTES:
                raise ApiProblem(413, "file_too_large", "Файл превышает 25 МБ")
            body.extend(chunk)
        try:
            name = unquote(file_name, errors="strict")
            return await run_in_threadpool(target.store, scope, key, name, bytes(body))
        except UnicodeDecodeError as error:
            raise ApiProblem(422, "invalid_file_name", "Недопустимое имя файла") from error
        except InvalidFile as error:
            raise ApiProblem(422, "invalid_file", str(error)) from error
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже загрузил другой файл"
            ) from error
        except OSError as error:
            raise ApiProblem(503, "files_unavailable", "Хранилище файлов недоступно") from error

    return router
