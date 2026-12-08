import pytest
from pydantic import ValidationError

from synapsex.modules.knowledge.notes import WorkspaceNoteInput


def test_note_accepts_formatting_source_but_rejects_invalid_fields() -> None:
    assert WorkspaceNoteInput(title="  Plan  ", body="**Plan**").title == "Plan"
    for fields in ({"body": "\x00"}, {"status": "deleted"}, {"pinned": "true"}, {"title": " "}):
        with pytest.raises(ValidationError):
            WorkspaceNoteInput.model_validate({"title": "Plan", "body": "", **fields})
