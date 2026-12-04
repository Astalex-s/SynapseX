from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import TypeAdapter, ValidationError

from synapsex.api_contract import ApiProblem, MoneyAmount, UtcDateTime
from synapsex.modules.planning.inbox import InboxItem, decode_cursor, encode_cursor
from synapsex.modules.planning.router import read_version_tag


def test_cursor_keeps_workspace_and_utc_position() -> None:
    timestamp = datetime(2026, 12, 4, 15, 5, tzinfo=timezone(timedelta(hours=5)))
    item = InboxItem(
        id=uuid4(),
        workspace_id=uuid4(),
        body="Synthetic",
        version=1,
        created_at=timestamp,
        updated_at=timestamp,
    )
    cursor = encode_cursor(item)
    position, item_id = decode_cursor(cursor, item.workspace_id)
    assert position == timestamp and position.tzinfo == UTC and item_id == item.id
    with pytest.raises(ValueError):
        decode_cursor(cursor, uuid4())
    with pytest.raises(ValueError):
        decode_cursor("!!", item.workspace_id)


def test_version_tags_are_single_strong_bounded_values() -> None:
    assert read_version_tag('"5"') == 5
    for wrong in ("*", 'W/"1"', '"1","2"', '"9223372036854775808"'):
        with pytest.raises(ApiProblem) as failure:
            read_version_tag(wrong)
        assert failure.value.status_code == 400
    with pytest.raises(ApiProblem) as missing:
        read_version_tag(None)
    assert missing.value.status_code == 428


def test_json_money_values_are_decimal_strings_and_dates_are_utc() -> None:
    amount = TypeAdapter(MoneyAmount)
    value = amount.validate_json('"120.3100"')
    assert value == Decimal("120.3100")
    assert amount.dump_json(value) == b'"120.3100"'
    for wrong in ("120.31", '"0.00001"', '"NaN"'):
        with pytest.raises(ValidationError):
            amount.validate_json(wrong)
    timestamp = TypeAdapter(UtcDateTime)
    assert timestamp.dump_json(timestamp.validate_python("2026-12-04T15:00:00+05:00")) == (
        b'"2026-12-04T10:00:00Z"'
    )
    with pytest.raises(ValidationError):
        timestamp.validate_python("2026-12-04T15:00:00")
