from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator


class EventRecurrence(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rrule: Literal["FREQ=DAILY", "FREQ=WEEKLY"]
    time_zone: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    until: date | None = None

    @field_validator("time_zone")
    @classmethod
    def validate_time_zone(cls, key: str) -> str:
        try:
            ZoneInfo(key)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise ValueError("Укажите известный часовой пояс") from error
        return key


def recurrence_step(rule: EventRecurrence) -> int:
    return 1 if rule.rrule == "FREQ=DAILY" else 7


def occurrence_on(
    first: datetime, local_first: datetime, day: date, zone: ZoneInfo
) -> datetime | None:
    if day == local_first.date():
        return first
    local = datetime.combine(day, local_first.time(), tzinfo=zone).replace(fold=0)
    candidate = local.astimezone(UTC)
    # RFC 5545 omits nonexistent wall times and uses the first instant of a repeated hour.
    return (
        candidate
        if candidate.astimezone(zone).replace(tzinfo=None) == local.replace(tzinfo=None)
        else None
    )


def matches_occurrence(rule: EventRecurrence, first: datetime, target: datetime) -> bool:
    if target < first:
        return False
    zone = ZoneInfo(rule.time_zone)
    local_first = first.astimezone(zone)
    day = target.astimezone(zone).date()
    offset = (day - local_first.date()).days
    if (
        offset < 0
        or offset % recurrence_step(rule)
        or (rule.until is not None and day > rule.until)
    ):
        return False
    return occurrence_on(first, local_first, day, zone) == target


def occurrence_starts(
    rule: EventRecurrence,
    first: datetime,
    duration: timedelta,
    start: datetime,
    end: datetime,
    after: datetime | None,
) -> Iterator[datetime]:
    zone = ZoneInfo(rule.time_zone)
    local_first = first.astimezone(zone)
    first_day = local_first.date()
    step = recurrence_step(rule)
    # Jump to the requested window. An event that began earlier may still overlap it.
    earliest = first if duration >= start - first else start - duration
    if after is not None:
        earliest = max(earliest, after)
    begin_offset = max(0, (earliest.astimezone(zone).date() - first_day).days)
    last_day = end.astimezone(zone).date()
    if rule.until is not None:
        last_day = min(last_day, rule.until)
    last_offset = (last_day - first_day).days
    for offset in range(begin_offset - begin_offset % step, last_offset + 1, step):
        day = first_day + timedelta(days=offset)
        candidate = occurrence_on(first, local_first, day, zone)
        if (
            candidate is not None
            and candidate < end
            and start - candidate < duration
            and (after is None or candidate > after)
        ):
            yield candidate
