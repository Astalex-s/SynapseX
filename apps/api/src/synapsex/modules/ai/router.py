from uuid import UUID

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from synapsex.api_contract import ApiProblem, problem_responses
from synapsex.identity.router import CsrfHeader, OriginHeader, SessionCookie
from synapsex.identity.service import IdentityService
from synapsex.modules.planning.router import IdempotencyKey, authorize_workspace

from .accounting import BudgetedGateway
from .gateway import ModelUnavailable, ProviderOutcomeUnknown, ProviderRejected
from .ledger import BudgetExceeded, RunAlreadyReserved


class GenerationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=100)
    prompt: str = Field(min_length=1, max_length=8_000, pattern=r"\S")
    max_output_tokens: int = Field(strict=True, ge=1, le=4096)


class GenerationOutput(BaseModel):
    run_id: UUID
    model: str
    text: str
    input_tokens: int | None
    output_tokens: int | None
    cost: str | None
    currency: str
    price_version: str


def generation_router(
    identity: IdentityService | None, gateway: BudgetedGateway | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{scope}/ai",
        tags=["ai"],
        responses=problem_responses(401, 403, 404, 409, 422, 429, 503, 504),
    )

    @router.post("/generate", operation_id="generate_ai_text")
    async def generate(
        scope: UUID,
        payload: GenerationInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> GenerationOutput:
        await run_in_threadpool(
            authorize_workspace, identity, scope, cookie, origin, (request_origin, csrf)
        )
        response.headers["Cache-Control"] = "no-store"
        if gateway is None:
            raise ApiProblem(503, "ai_unavailable", "AI-провайдер не настроен")
        try:
            # Bound cost using each candidate's full context until an adapter
            # can provide a trusted tokenizer for its request format.
            result = await gateway.generate(
                scope,
                key,
                payload.model,
                payload.prompt,
                input_tokens=len(payload.prompt.encode("utf-8")),
                max_output_tokens=payload.max_output_tokens,
                reserve_full_context=True,
            )
        except ModelUnavailable as error:
            raise ApiProblem(
                422, "ai_model_unavailable", "Модель недоступна или превышен лимит"
            ) from error
        except BudgetExceeded as error:
            raise ApiProblem(409, "ai_budget_exceeded", "Недостаточно бюджета AI") from error
        except RunAlreadyReserved as error:
            raise ApiProblem(409, "ai_run_exists", "Запрос уже зарегистрирован") from error
        except ProviderRejected as error:
            raise ApiProblem(429, "ai_provider_rejected", "Провайдер отклонил запрос") from error
        except ProviderOutcomeUnknown as error:
            raise ApiProblem(
                504, "ai_outcome_pending", "Результат запроса и расходы уточняются"
            ) from error
        return GenerationOutput(
            run_id=key,
            model=result.model.id,
            text=result.text,
            input_tokens=result.usage.input_tokens if result.usage else None,
            output_tokens=result.usage.output_tokens if result.usage else None,
            cost=str(result.cost) if result.cost is not None else None,
            currency=result.model.price.currency,
            price_version=result.model.price.version,
        )

    return router
