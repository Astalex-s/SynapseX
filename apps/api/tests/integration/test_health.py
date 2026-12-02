import pytest
from fastapi.testclient import TestClient

from synapsex.bootstrap.app import app


def test_health_over_http() -> None:
    with TestClient(app) as client:
        response = client.get("/api/v1/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["Cache-Control"] == "no-store"


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_schema_and_documentation_are_not_served(path: str) -> None:
    with TestClient(app) as client:
        assert client.get(path).status_code == 404
