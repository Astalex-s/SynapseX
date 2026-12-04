import hmac
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Header, HTTPException, Response
from pydantic import BaseModel, Field

from synapsex.api_contract import problem_responses

from .credentials import csrf_token
from .service import Identity, IdentityService, Workspace

COOKIE_NAME = "__Host-synapsex_session"
SessionCookie = Annotated[str | None, Cookie(alias=COOKIE_NAME, max_length=128)]
OriginHeader = Annotated[str | None, Header(alias="Origin")]
CsrfHeader = Annotated[str | None, Header(alias="X-CSRF-Token", max_length=128)]


class LoginInput(BaseModel):
    email: str = Field(min_length=1, max_length=254)
    password: str = Field(
        min_length=1, max_length=1024, repr=False, json_schema_extra={"writeOnly": True}
    )


class SessionInfo(BaseModel):
    user_id: UUID
    email: str
    csrf_token: str


def require_origin(origin: str | None, public_origin: str) -> None:
    if origin != public_origin:
        raise HTTPException(403, "Недопустимый источник запроса")


def require_session(service: IdentityService | None, token: str | None) -> tuple[str, Identity]:
    if token is not None:
        if service is None:
            raise HTTPException(503, "Вход пока недоступен")
        identity = service.authenticate(token)
        if identity is not None:
            return token, identity
    raise HTTPException(401, "Войдите в SynapseX")


def require_csrf(token: str, csrf: str | None) -> None:
    if csrf is None or not hmac.compare_digest(csrf.encode(), csrf_token(token).encode()):
        raise HTTPException(403, "Проверка CSRF не пройдена")


def identity_router(service: IdentityService | None, public_origin: str) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1", tags=["identity"], responses=problem_responses(401, 403, 404, 422, 503)
    )

    def configured_service() -> IdentityService:
        if service is None:
            raise HTTPException(503, "Вход пока недоступен")
        return service

    @router.post("/session", operation_id="create_session", status_code=204)
    def login(
        body: LoginInput, origin: OriginHeader = None, cookie: SessionCookie = None
    ) -> Response:
        require_origin(origin, public_origin)
        configured = configured_service()
        token = configured.login(body.email, body.password, cookie)
        if token is None:
            raise HTTPException(401, "Неверные данные для входа")
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        response.set_cookie(
            COOKIE_NAME,
            token,
            max_age=int(configured.session_lifetime.total_seconds()),
            secure=True,
            httponly=True,
            samesite="lax",
        )
        return response

    @router.get("/session", operation_id="get_session")
    def current_session(response: Response, cookie: SessionCookie = None) -> SessionInfo:
        token, identity = require_session(service, cookie)
        response.headers["Cache-Control"] = "no-store"
        return SessionInfo(
            user_id=identity.user_id, email=identity.email, csrf_token=csrf_token(token)
        )

    @router.delete("/session", operation_id="delete_session", status_code=204)
    def logout(
        origin: OriginHeader = None, cookie: SessionCookie = None, csrf: CsrfHeader = None
    ) -> Response:
        require_origin(origin, public_origin)
        token, _ = require_session(service, cookie)
        require_csrf(token, csrf)
        configured_service().logout(token)
        response = Response(status_code=204, headers={"Cache-Control": "no-store"})
        response.delete_cookie(COOKIE_NAME, secure=True, httponly=True, samesite="lax")
        return response

    @router.get("/workspaces", operation_id="list_workspaces")
    def list_workspaces(
        response: Response, cookie: SessionCookie = None, after: UUID | None = None
    ) -> list[Workspace]:
        _, identity = require_session(service, cookie)
        response.headers["Cache-Control"] = "no-store"
        return configured_service().visible_workspaces(identity.user_id, after=after)

    @router.get("/workspaces/{workspace_id}", operation_id="get_workspace")
    def get_workspace(
        workspace_id: UUID, response: Response, cookie: SessionCookie = None
    ) -> Workspace:
        _, identity = require_session(service, cookie)
        results = configured_service().visible_workspaces(
            identity.user_id, workspace_id=workspace_id
        )
        if not results:
            raise HTTPException(404, "Рабочее пространство не найдено")
        response.headers["Cache-Control"] = "no-store"
        return results[0]

    return router
