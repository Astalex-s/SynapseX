from datetime import timedelta
from os import environ
from typing import Literal

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import create_engine

from synapsex.identity.database import database_url
from synapsex.identity.router import identity_router
from synapsex.identity.service import IdentityService

app = FastAPI(
    title="SynapseX API",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

identity_database = database_url()
public_origin = environ.get("SYNAPSEX_PUBLIC_ORIGIN", "https://localhost")
session_lifetime = timedelta(hours=12)
identity = (
    IdentityService(
        create_engine(identity_database, pool_pre_ping=True, hide_parameters=True), session_lifetime
    )
    if identity_database
    else None
)
app.include_router(identity_router(identity, public_origin))


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, error: RequestValidationError) -> JSONResponse:
    # Validation errors can contain the submitted password in their input field.
    details = [
        {"loc": item["loc"], "msg": item["msg"], "type": item["type"]} for item in error.errors()
    ]
    return JSONResponse({"detail": details}, status_code=422, headers={"Cache-Control": "no-store"})


class HealthResponse(BaseModel):
    status: Literal["ok"]


# Liveness is public and deliberately contains no workspace or dependency data.
@app.get("/api/v1/health", operation_id="get_api_health", response_model=HealthResponse)
def health(response: Response) -> HealthResponse:
    response.headers["Cache-Control"] = "no-store"
    return HealthResponse(status="ok")
