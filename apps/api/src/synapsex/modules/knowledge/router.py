from uuid import UUID

from fastapi import APIRouter, Response

from synapsex.api_contract import ApiProblem, problem_responses
from synapsex.identity.router import CsrfHeader, OriginHeader, SessionCookie
from synapsex.identity.service import IdentityService
from synapsex.modules.planning.inbox import IdempotencyConflict, VersionConflict
from synapsex.modules.planning.router import (
    VERSION_HEADERS,
    IdempotencyKey,
    IfMatch,
    PageLimit,
    authorize_workspace,
    read_version_tag,
)

from .notes import Note, NoteNotFound, NotePage, Notes, NoteStatus, WorkspaceNoteInput


def versioned(response: Response, note: Note) -> Note:
    response.headers["ETag"] = f'"{note.version}"'
    return note


def note_router(identity: IdentityService | None, notes: Notes | None, origin: str) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}/notes",
        tags=["notes"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def authorize(
        scope: UUID,
        cookie: SessionCookie,
        response: Response,
        mutation: tuple[str | None, str | None] | None = None,
    ) -> Notes:
        authorize_workspace(identity, scope, cookie, origin, mutation)
        if notes is None:
            raise ApiProblem(503, "notes_unavailable", "Заметки недоступны")
        response.headers["Cache-Control"] = "no-store"
        return notes

    @router.get("", operation_id="list_notes", responses=problem_responses(400))
    def list_notes(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        status: NoteStatus = "active",
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> NotePage:
        service = authorize(workspace_id, cookie, response)
        try:
            return service.list(workspace_id, status, after, limit)
        except NoteNotFound as error:
            raise ApiProblem(400, "note_cursor_expired", "Обновите список заметок") from error

    @router.get(
        "/{note_id}", operation_id="get_note", responses={200: {"headers": VERSION_HEADERS}}
    )
    def get_note(
        workspace_id: UUID, note_id: UUID, response: Response, cookie: SessionCookie = None
    ) -> Note:
        service = authorize(workspace_id, cookie, response)
        try:
            return versioned(response, service.get(workspace_id, note_id))
        except NoteNotFound as error:
            raise ApiProblem(404, "note_not_found", "Заметка не найдена") from error

    @router.post(
        "",
        operation_id="create_note",
        status_code=201,
        responses={**problem_responses(409), 201: {"headers": VERSION_HEADERS}},
    )
    def create_note(
        workspace_id: UUID,
        payload: WorkspaceNoteInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Note:
        service = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            return versioned(response, service.create(workspace_id, key, payload))
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже создал другую заметку"
            ) from error

    @router.patch(
        "/{note_id}",
        operation_id="update_note",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def update_note(
        workspace_id: UUID,
        note_id: UUID,
        payload: WorkspaceNoteInput,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Note:
        service = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            return versioned(
                response, service.change(workspace_id, note_id, read_version_tag(if_match), payload)
            )
        except NoteNotFound as error:
            raise ApiProblem(404, "note_not_found", "Заметка не найдена") from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Заметка уже изменилась") from error

    return router
