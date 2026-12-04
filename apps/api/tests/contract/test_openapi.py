from synapsex.bootstrap.app import app


def test_health_operation_has_a_versioned_contract() -> None:
    operation = app.openapi()["paths"]["/api/v1/health"]["get"]
    response = operation["responses"]["200"]["content"]["application/json"]

    assert operation["operationId"] == "get_api_health"
    assert response["schema"]["$ref"] == "#/components/schemas/HealthResponse"


def test_inbox_contract_describes_version_headers_and_problem_details() -> None:
    paths = app.openapi()["paths"]
    route = paths["/api/v1/workspaces/{workspace_id}/inbox"]
    assert route["post"]["operationId"] == "create_inbox_item"
    assert any(value["name"] == "Idempotency-Key" for value in route["post"]["parameters"])
    assert set(route["post"]["responses"]["201"]["headers"]) == {"ETag", "Location"}
    patch = paths["/api/v1/workspaces/{workspace_id}/inbox/{item_id}"]["patch"]
    for status in ("409", "422", "428"):
        problem = patch["responses"][status]["content"]["application/problem+json"]["schema"]
        assert {"status", "code", "detail", "request_id"}.issubset(problem["required"])
