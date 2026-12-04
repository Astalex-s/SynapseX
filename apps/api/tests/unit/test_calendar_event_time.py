from datetime import UTC, date, datetime, timedelta

import pytest
from pydantic import ValidationError

from synapsex.modules.planning.calendar_events import EventInput
from synapsex.modules.planning.calendar_recurrence import (
    EventRecurrence,
    matches_occurrence,
    occurrence_starts,
)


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


def test_daily_series_skips_unavailable_local_time_and_includes_until_day() -> None:
    rule = EventRecurrence(
        rrule="FREQ=DAILY", time_zone="America/New_York", until=date(2026, 3, 10)
    )
    first = datetime(2026, 3, 7, 7, 30, tzinfo=UTC)
    starts = list(
        occurrence_starts(
            rule, first, timedelta(minutes=45), first, datetime(2026, 3, 12, tzinfo=UTC), None
        )
    )
    assert starts == [
        first,
        datetime(2026, 3, 9, 6, 30, tzinfo=UTC),
        datetime(2026, 3, 10, 6, 30, tzinfo=UTC),
    ]


def test_weekly_series_uses_first_repeated_hour_and_resumes_after_cursor() -> None:
    rule = EventRecurrence(rrule="FREQ=WEEKLY", time_zone="America/New_York")
    first = datetime(2026, 10, 25, 5, 30, tzinfo=UTC)
    repeated_hour = datetime(2026, 11, 1, 5, 30, tzinfo=UTC)
    end = datetime(2026, 11, 9, tzinfo=UTC)
    duration = timedelta(hours=1)
    assert list(occurrence_starts(rule, first, duration, first, end, None)) == [
        first,
        repeated_hour,
        datetime(2026, 11, 8, 6, 30, tzinfo=UTC),
    ]
    assert list(occurrence_starts(rule, first, duration, first, end, repeated_hour)) == [
        datetime(2026, 11, 8, 6, 30, tzinfo=UTC)
    ]


def test_exception_targets_only_the_scheduled_instant_in_a_repeated_hour() -> None:
    rule = EventRecurrence(rrule="FREQ=WEEKLY", time_zone="America/New_York")
    first = datetime(2026, 10, 25, 5, 30, tzinfo=UTC)
    assert matches_occurrence(rule, first, datetime(2026, 11, 1, 5, 30, tzinfo=UTC))
    assert not matches_occurrence(rule, first, datetime(2026, 11, 1, 6, 30, tzinfo=UTC))
    assert not matches_occurrence(rule, first, datetime(2026, 11, 2, 6, 30, tzinfo=UTC))
