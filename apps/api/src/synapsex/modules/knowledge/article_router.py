from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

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

from .articles import (
    Article,
    ArticleHistory,
    ArticleInput,
    ArticleNotFound,
    ArticlePage,
    Articles,
    Category,
)


def article_router(
    identity: IdentityService | None, articles: Articles | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{scope}/knowledge",
        tags=["knowledge"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def authorize(
        scope: UUID,
        cookie: SessionCookie,
        response: Response,
        mutation: tuple[str | None, str | None] | None = None,
    ) -> Articles:
        authorize_workspace(identity, scope, cookie, origin, mutation)
        if articles is None:
            raise ApiProblem(503, "knowledge_unavailable", "База знаний недоступна")
        response.headers["Cache-Control"] = "no-store"
        return articles

    def missing() -> ApiProblem:
        return ApiProblem(404, "article_not_found", "Карточка не найдена")

    def versioned(response: Response, article: Article) -> Article:
        response.headers["ETag"] = f'"{article.version}"'
        return article

    @router.get("", operation_id="list_knowledge_articles")
    def list_articles(
        scope: UUID,
        response: Response,
        cookie: SessionCookie = None,
        category: Category | None = None,
        query: Annotated[str, Query(max_length=100)] = "",
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> ArticlePage:
        return authorize(scope, cookie, response).list(scope, category, query.strip(), after, limit)

    @router.get(
        "/{article_id}",
        operation_id="get_knowledge_article",
        responses={200: {"headers": VERSION_HEADERS}},
    )
    def get_article(
        scope: UUID, article_id: UUID, response: Response, cookie: SessionCookie = None
    ) -> Article:
        try:
            return versioned(response, authorize(scope, cookie, response).get(scope, article_id))
        except ArticleNotFound as error:
            raise missing() from error

    @router.get("/{article_id}/versions", operation_id="list_knowledge_versions")
    def history(
        scope: UUID,
        article_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: Annotated[int, Query(ge=0, le=MAX_DATABASE_VERSION)] = 0,
        limit: PageLimit = 10,
    ) -> ArticleHistory:
        try:
            return authorize(scope, cookie, response).history(scope, article_id, after, limit)
        except ArticleNotFound as error:
            raise missing() from error

    @router.post(
        "",
        operation_id="create_knowledge_article",
        status_code=201,
        responses={**problem_responses(409), 201: {"headers": VERSION_HEADERS}},
    )
    def create(
        scope: UUID,
        payload: ArticleInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Article:
        service = authorize(scope, cookie, response, (request_origin, csrf))
        try:
            return versioned(response, service.create(scope, key, payload))
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже создал другую карточку"
            ) from error

    @router.patch(
        "/{article_id}",
        operation_id="update_knowledge_article",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def change(
        scope: UUID,
        article_id: UUID,
        payload: ArticleInput,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Article:
        service = authorize(scope, cookie, response, (request_origin, csrf))
        try:
            return versioned(
                response, service.change(scope, article_id, read_version_tag(if_match), payload)
            )
        except ArticleNotFound as error:
            raise missing() from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Карточка уже изменилась") from error

    return router
