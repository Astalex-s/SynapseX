import pytest
from pydantic import ValidationError

from synapsex.modules.projects.service import ProjectInput


def test_project_input_requires_visible_name_and_postgres_text() -> None:
    project = ProjectInput(name="  План  ", description="Первая строка\nВторая строка")
    assert project.name == "План"
    assert project.description.splitlines() == ["Первая строка", "Вторая строка"]
    for fields in ({"name": "  "}, {"name": "bad\x00"}, {"name": "Plan", "description": "\x00"}):
        with pytest.raises(ValidationError):
            ProjectInput.model_validate(fields)
