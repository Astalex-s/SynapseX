from datetime import UTC, datetime, timedelta

from synapsex.modules.planning.focus import FocusClock


def test_focus_clock_excludes_pauses_and_caps_elapsed_time_at_deadline() -> None:
    start = datetime(2026, 12, 5, tzinfo=UTC)
    resumed = start + timedelta(minutes=5)
    clock = FocusClock(
        planned_seconds=60,
        elapsed_ms=12_750,
        started_at=start,
        active_since=resumed,
        ended_at=None,
    )
    assert clock.elapsed_at(resumed + timedelta(seconds=2, milliseconds=500)) == 15_250
    deadline = resumed + timedelta(milliseconds=47_250)
    assert clock.end_at(deadline - timedelta(milliseconds=1)) is None
    assert clock.end_at(deadline) == deadline
    assert clock.elapsed_at(resumed + timedelta(hours=1)) == 60_000
    paused = clock.model_copy(update={"active_since": None})
    assert paused.elapsed_at(resumed + timedelta(hours=1)) == 12_750
    assert paused.end_at(resumed + timedelta(hours=1)) is None
