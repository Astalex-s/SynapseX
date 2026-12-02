import pytest
from pydantic import ValidationError

from synapsex.bootstrap.app import HealthResponse


def test_health_response_accepts_only_ok() -> None:
    assert HealthResponse(status="ok").model_dump() == {"status": "ok"}

    with pytest.raises(ValidationError):
        HealthResponse.model_validate({"status": "unavailable"})
