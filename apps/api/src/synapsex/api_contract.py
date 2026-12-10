from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    Field,
    WithJsonSchema,
)
from starlette.exceptions import HTTPException


class ProblemDetails(BaseModel):
    type: str
    title: str
    status: int
    detail: str
    code: str
    request_id: str


class ApiProblem(HTTPException):
    def __init__(self, status_code: int, code: str, detail: str) -> None:
        super().__init__(status_code, detail)
        self.code = code


PROBLEMS = {
    400: ("invalid_request", "Некорректный запрос"),
    401: ("authentication_required", "Требуется вход"),
    403: ("access_denied", "Доступ запрещён"),
    404: ("not_found", "Не найдено"),
    405: ("method_not_allowed", "Метод недоступен"),
    409: ("conflict", "Конфликт"),
    413: ("payload_too_large", "Слишком большой файл"),
    415: ("unsupported_media_type", "Неподдерживаемый тип данных"),
    422: ("validation_error", "Ошибка проверки данных"),
    428: ("precondition_required", "Требуется условие обновления"),
    429: ("too_many_requests", "Слишком много запросов"),
    503: ("service_unavailable", "Сервис недоступен"),
    504: ("gateway_timeout", "Истекло время ожидания провайдера"),
}


def problem_responses(*status_codes: int) -> dict[int | str, dict[str, object]]:
    return {
        status: {
            "description": PROBLEMS[status][1],
            "content": {"application/problem+json": {"schema": ProblemDetails.model_json_schema()}},
        }
        for status in status_codes
    }


def problem_response(
    status: int, detail: str, *, code: str | None = None, headers: Mapping[str, str] | None = None
) -> JSONResponse:
    default_code, title = PROBLEMS.get(status, ("http_error", "Ошибка запроса"))
    request_id = str(uuid4())
    problem = ProblemDetails(
        type=f"urn:synapsex:problem:{code or default_code}",
        title=title,
        status=status,
        detail=detail,
        code=code or default_code,
        request_id=request_id,
    )
    return JSONResponse(
        problem.model_dump(),
        status_code=status,
        media_type="application/problem+json",
        headers={**(headers or {}), "Cache-Control": "no-store", "X-Request-ID": request_id},
    )


def register_problem_handlers(app: FastAPI) -> None:
    async def http_error(request: Request, error: Exception) -> JSONResponse:
        if not isinstance(error, HTTPException):
            raise error
        detail = error.detail if isinstance(error.detail, str) else "Запрос не выполнен"
        return problem_response(
            error.status_code,
            detail,
            code=error.code if isinstance(error, ApiProblem) else None,
            headers=error.headers,
        )

    async def invalid_input(request: Request, error: Exception) -> JSONResponse:
        # A Pydantic error can contain the submitted password or private record text.
        return problem_response(422, "Проверьте поля и параметры запроса")

    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, invalid_input)


def as_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


def require_decimal_string(value: object) -> object:
    if not isinstance(value, (str, Decimal)):
        raise ValueError("Decimal values must be supplied as strings")
    return value


UtcDateTime = Annotated[AwareDatetime, AfterValidator(as_utc)]
# Monetary endpoints can use this type without introducing a float in JSON or TypeScript.
MoneyAmount = Annotated[
    Decimal,
    Field(max_digits=18, decimal_places=4, allow_inf_nan=False),
    BeforeValidator(require_decimal_string),
    WithJsonSchema({"type": "string", "format": "decimal"}, mode="validation"),
]
