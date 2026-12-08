import pytest
from pydantic import ValidationError

from synapsex.modules.planning.tasks import TaskDetails
from synapsex.modules.projects.members import ProjectMemberChange
from synapsex.modules.projects.milestones import MilestoneChange, MilestoneInput
from synapsex.modules.projects.service import ProjectArchive, ProjectInput


def test_access_change_requires_password_and_explicit_action() -> None:
    request = {"email": "member@example.test", "password": "synthetic", "grant": False}
    assert ProjectMemberChange.model_validate(request).grant is False
    with pytest.raises(ValidationError):
        ProjectMemberChange.model_validate({**request, "password": ""})
    with pytest.raises(ValidationError):
        ProjectMemberChange.model_validate({**request, "grant": "false"})


def test_project_archive_requires_an_explicit_boolean() -> None:
    assert ProjectArchive(archived=False).archived is False
    with pytest.raises(ValidationError):
        ProjectArchive.model_validate({"archived": "false"})


def test_project_input_requires_visible_name_and_postgres_text() -> None:
    project = ProjectInput(name="  План  ", description="Первая строка\nВторая строка")
    assert project.name == "План"
    assert project.description.splitlines() == ["Первая строка", "Вторая строка"]
    for fields in ({"name": "  "}, {"name": "bad\x00"}, {"name": "Plan", "description": "\x00"}):
        with pytest.raises(ValidationError):
            ProjectInput.model_validate(fields)


def test_task_details_preserve_omitted_project_and_explicit_detach() -> None:
    payload = {"title": "Task", "description": "", "priority": "normal", "estimate_seconds": None}
    assert "project_id" not in TaskDetails.model_validate(payload).model_dump(exclude_unset=True)
    detached = TaskDetails.model_validate({**payload, "project_id": None})
    assert "project_id" in detached.model_fields_set and detached.project_id is None


def test_milestones_require_a_title_and_explicit_boolean_completion() -> None:
    assert MilestoneInput(title="  Публикация  ").title == "Публикация"
    for fields in ({"title": "  "}, {"title": "\x00"}, {"title": "Plan", "due_date": "2092-02-31"}):
        with pytest.raises(ValidationError):
            MilestoneInput.model_validate(fields)
    with pytest.raises(ValidationError):
        MilestoneChange.model_validate({"completed": "false"})
