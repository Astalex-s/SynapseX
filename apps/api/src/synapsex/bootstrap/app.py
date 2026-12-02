from typing import Literal

from fastapi import FastAPI, Response
from pydantic import BaseModel

app = FastAPI(
    title="SynapseX API",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


class HealthResponse(BaseModel):
    status: Literal["ok"]


# Liveness is public and deliberately contains no workspace or dependency data.
@app.get("/api/v1/health", operation_id="get_api_health", response_model=HealthResponse)
def health(response: Response) -> HealthResponse:
    response.headers["Cache-Control"] = "no-store"
    return HealthResponse(status="ok")
