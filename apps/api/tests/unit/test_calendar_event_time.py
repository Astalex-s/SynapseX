from datetime import timedelta

import pytest
from pydantic import ValidationError

from synapsex.modules.planning.calendar_events import EventInput


def test_event_normalizes_offsets_across_clock_change() -> None:
    event = EventInput.model_validate(
        {
            "title": " Overnight meeting ",
            "starts_at": "2026-03-08T01:30:00-05:00",
            "ends_at": "2026-03-08T03:30:00-04:00",
        }
    )
    assert event.title == "Overnight meeting"
    assert event.ends_at - event.starts_at == timedelta(hours=1)
    assert event.starts_at.utcoffset() == timedelta(0)
    assert event.ends_at.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    "end",
    ["2026-03-08T03:30:00", "2026-03-08T02:30:00-04:00", "2026-03-08T06:00:00Z"],
)
def test_event_rejects_naive_or_nonpositive_intervals(end: str) -> None:
    with pytest.raises(ValidationError):
        EventInput.model_validate(
            {"title": "Invalid time", "starts_at": "2026-03-08T01:30:00-05:00", "ends_at": end}
        )
