from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, field_validator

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

from .encryption import SecretUnavailable
from .vault import AuditPage, EntryNotFound, ReauthenticationFailed, Vault, VaultEntry, VaultPage

Limit = Annotated[int, Query(ge=1, le=100)]


class StoreSecret(BaseModel):
    model_config = ConfigDict(extra="forbid")
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    value: SecretStr = Field(min_length=1, max_length=4096, repr=False)

    @field_validator("label")
    @classmethod
    def reject_null(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Label cannot contain a null character")
        return value


class ConfirmPassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(min_length=1, max_length=1024, repr=False)


class RevealedSecret(BaseModel):
    value: str = Field(repr=False)


def vault_router(
    identity: IdentityService | None, vault: Vault | None, public_origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}",
        tags=["vault"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def authorize(
        scope: UUID,
        cookie: str | None,
        response: Response,
        mutation: tuple[str | None, str | None] | None = None,
    ) -> tuple[Vault, IdentityService, UUID]:
        token, user = require_session(identity, cookie)
        if vault is None or identity is None:
            raise ApiProblem(503, "vault_unavailable", "Хранилище недоступно")
        if mutation is not None:
            require_origin(mutation[0], public_origin)
            require_csrf(token, mutation[1])
        membership = identity.visible_workspaces(user.user_id, workspace_id=scope)
        if not membership:
            raise ApiProblem(404, "workspace_not_found", "Рабочее пространство не найдено")
        if membership[0].role not in {"owner", "admin"}:
            raise ApiProblem(403, "vault_access_denied", "Требуются права администратора")
        response.headers["Cache-Control"] = "no-store"
        return vault, identity, user.user_id

    @router.get("/vault", operation_id="list_vault_entries")
    def list_entries(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: Limit = 25,
    ) -> VaultPage:
        service, _, _ = authorize(workspace_id, cookie, response)
        return service.list_entries(workspace_id, after, limit)

    @router.post("/vault", operation_id="create_vault_entry", status_code=201)
    def create_entry(
        workspace_id: UUID,
        payload: StoreSecret,
        response: Response,
        cookie: SessionCookie = None,
        origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> VaultEntry:
        service, _, actor = authorize(workspace_id, cookie, response, (origin, csrf))
        return service.create(
            workspace_id, actor, "vault", payload.label, payload.value.get_secret_value()
        )

    @router.post("/vault/{entry_id}/reveal", operation_id="reveal_vault_entry")
    def reveal(
        workspace_id: UUID,
        entry_id: UUID,
        payload: ConfirmPassword,
        response: Response,
        cookie: SessionCookie = None,
        origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> RevealedSecret:
        service, identity_service, actor = authorize(workspace_id, cookie, response, (origin, csrf))
        confirmed = identity_service.verify_current_password(
            actor, payload.password.get_secret_value()
        )
        try:
            return RevealedSecret(value=service.reveal(workspace_id, actor, entry_id, confirmed))
        except ReauthenticationFailed as error:
            raise ApiProblem(403, "reauth_failed", "Текущий пароль не подтверждён") from error
        except EntryNotFound as error:
            raise ApiProblem(404, "vault_entry_not_found", "Запись не найдена") from error
        except SecretUnavailable as error:
            raise ApiProblem(503, "vault_secret_unavailable", "Значение недоступно") from error

    @router.post("/ai-keys", operation_id="create_ai_key", status_code=201)
    def create_ai_key(
        workspace_id: UUID,
        payload: StoreSecret,
        response: Response,
        cookie: SessionCookie = None,
        origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> VaultEntry:
        service, _, actor = authorize(workspace_id, cookie, response, (origin, csrf))
        return service.create(
            workspace_id, actor, "ai_key", payload.label, payload.value.get_secret_value()
        )

    @router.get("/audit", operation_id="list_audit_events")
    def list_audit(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: Limit = 25,
    ) -> AuditPage:
        service, _, _ = authorize(workspace_id, cookie, response)
        return service.list_audit(workspace_id, after, limit)

    return router
