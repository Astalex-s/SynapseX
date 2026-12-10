from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from synapsex.api_contract import ApiProblem, problem_responses
from synapsex.identity.router import CsrfHeader, OriginHeader, SessionCookie
from synapsex.identity.service import IdentityService
from synapsex.modules.planning.inbox import IdempotencyConflict
from synapsex.modules.planning.router import (
    MAX_DATABASE_VERSION,
    IdempotencyKey,
    PageLimit,
    authorize_workspace,
)

from .conversations import (
    ChatMessage,
    Conversation,
    ConversationInput,
    ConversationNotFound,
    ConversationPage,
    Conversations,
    MessageInput,
    MessagePage,
)


def conversation_router(
    identity: IdentityService | None, storage: Conversations | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{scope}/ai/conversations",
        tags=["conversations"],
        responses=problem_responses(401, 403, 404, 409, 422, 503),
    )

    def authorize(
        scope: UUID,
        cookie: SessionCookie,
        response: Response,
        mutation: tuple[str | None, str | None] | None = None,
    ) -> tuple[Conversations, UUID]:
        actor = authorize_workspace(identity, scope, cookie, origin, mutation)
        if storage is None:
            raise ApiProblem(503, "conversations_unavailable", "Диалоги недоступны")
        response.headers["Cache-Control"] = "no-store"
        return storage, actor

    @router.get("", operation_id="list_ai_conversations")
    def index(
        scope: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> ConversationPage:
        service, actor = authorize(scope, cookie, response)
        return service.list(scope, actor, after, limit)

    @router.post("", operation_id="create_ai_conversation", status_code=201)
    def create(
        scope: UUID,
        payload: ConversationInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Conversation:
        service, actor = authorize(scope, cookie, response, (request_origin, csrf))
        try:
            return service.create(scope, actor, key, payload.title)
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже создал другой диалог"
            ) from error

    @router.get("/{conversation_id}/messages", operation_id="list_ai_conversation_messages")
    def history(
        scope: UUID,
        conversation_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        before: Annotated[int | None, Query(ge=1, le=MAX_DATABASE_VERSION)] = None,
        limit: PageLimit = 25,
    ) -> MessagePage:
        service, actor = authorize(scope, cookie, response)
        try:
            return service.history(scope, actor, conversation_id, before, limit)
        except ConversationNotFound as error:
            raise ApiProblem(404, "conversation_not_found", "Диалог не найден") from error

    @router.post(
        "/{conversation_id}/messages",
        operation_id="append_ai_conversation_message",
        status_code=201,
    )
    def append(
        scope: UUID,
        conversation_id: UUID,
        payload: MessageInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> ChatMessage:
        service, actor = authorize(scope, cookie, response, (request_origin, csrf))
        try:
            return service.append(scope, actor, conversation_id, key, payload.body)
        except ConversationNotFound as error:
            raise ApiProblem(404, "conversation_not_found", "Диалог не найден") from error
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже сохранил другое сообщение"
            ) from error

    return router
