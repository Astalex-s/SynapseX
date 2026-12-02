from synapsex.bootstrap.app import app


def test_health_operation_has_a_versioned_contract() -> None:
    operation = app.openapi()["paths"]["/api/v1/health"]["get"]
    response = operation["responses"]["200"]["content"]["application/json"]

    assert operation["operationId"] == "get_api_health"
    assert response["schema"]["$ref"] == "#/components/schemas/HealthResponse"
