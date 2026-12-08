from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel
from sqlalchemy import Engine, Text, func, literal, literal_column, select, tuple_

from synapsex.api_contract import ApiProblem, problem_responses
from synapsex.identity.router import SessionCookie
from synapsex.identity.service import IdentityService
from synapsex.modules.planning.router import PageLimit, authorize_workspace

from .articles import current, item, revision
from .notes import note

SearchKind = Literal["article", "note"]


class SearchCursor(BaseModel):
    id: UUID
    kind: SearchKind


class SearchHit(SearchCursor):
    title: str


class SearchPage(BaseModel):
    items: list[SearchHit]
    next_cursor: SearchCursor | None


def search_knowledge(
    engine: Engine, scope: UUID, query: str, cursor: SearchCursor | None, limit: int
) -> SearchPage:
    config = literal_column("'simple'", Text())
    terms = func.plainto_tsquery(config, query)
    # Restrict both branches before combining them. Historical revisions and vault data
    # never enter the searchable result set.
    articles = (
        select(item.id, literal("article").label("kind"), revision.title)
        .select_from(current)
        .where(
            item.workspace_id == scope,
            func.to_tsvector(
                config,
                func.concat_ws(
                    " ", revision.title, revision.body, func.array_to_string(revision.tags, " ")
                ),
            ).bool_op("@@")(terms),
        )
    )
    notes = select(note.id, literal("note").label("kind"), note.title).where(
        note.workspace_id == scope,
        func.to_tsvector(config, func.concat_ws(" ", note.title, note.body)).bool_op("@@")(terms),
    )
    hits = articles.union_all(notes).subquery()
    statement = select(hits)
    if cursor:
        statement = statement.where(
            tuple_(hits.c.id, hits.c.kind) < tuple_(literal(cursor.id), literal(cursor.kind))
        )
    with engine.connect() as connection:
        rows = (
            connection.execute(
                statement.order_by(hits.c.id.desc(), hits.c.kind.desc()).limit(limit + 1)
            )
            .mappings()
            .all()
        )
    results = [SearchHit.model_validate(row) for row in rows[:limit]]
    next_cursor = (
        SearchCursor(id=results[-1].id, kind=results[-1].kind) if len(rows) > limit else None
    )
    return SearchPage(items=results, next_cursor=next_cursor)


def search_router(
    identity: IdentityService | None, engine: Engine | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{scope}/search",
        tags=["search"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    @router.get("", operation_id="search_workspace_knowledge")
    def search(
        scope: UUID,
        response: Response,
        query: Annotated[str, Query(min_length=1, max_length=100)],
        cookie: SessionCookie = None,
        limit: PageLimit = 25,
        after_id: UUID | None = None,
        after_kind: SearchKind | None = None,
    ) -> SearchPage:
        authorize_workspace(identity, scope, cookie, origin)
        if engine is None:
            raise ApiProblem(503, "search_unavailable", "Поиск недоступен")
        if (after_id is None) != (after_kind is None):
            raise ApiProblem(422, "invalid_search_cursor", "Обновите результаты поиска")
        response.headers["Cache-Control"] = "no-store"
        cursor = SearchCursor(id=after_id, kind=after_kind) if after_id and after_kind else None
        return search_knowledge(engine, scope, query.strip(), cursor, limit)

    return router
