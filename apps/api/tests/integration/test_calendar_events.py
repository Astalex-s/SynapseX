import os
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, insert, select, update

from synapsex.api_contract import register_problem_handlers
from synapsex.identity.router import identity_router
from synapsex.identity.schema import memberships, sessions, users, workspaces
from synapsex.identity.service import IdentityService
from synapsex.modules.notifications.reminders import ReminderService
from synapsex.modules.notifications.schema import event_reminders
from synapsex.modules.planning.calendar_events import CalendarEventService
from synapsex.modules.planning.router import calendar_event_router, reminder_router
from synapsex.modules.planning.schema import calendar_events, recurrence_exceptions

ORIGIN = "https://synapsex.test"
PASSWORD = "synthetic-only-calendar-test-password"


def test_calendar_event_period_retries_and_workspace_access() -> None:
    owner_url = os.getenv("SYNAPSEX_TEST_MIGRATION_DATABASE_URL")
    runtime_url = os.getenv("SYNAPSEX_TEST_DATABASE_URL")
    if not owner_url or not runtime_url:
        pytest.skip("Set both connection URLs for an isolated, migrated test PostgreSQL")
    owner = create_engine(owner_url, hide_parameters=True)
    runtime = create_engine(runtime_url, hide_parameters=True)
    user, outsider, scope = uuid4(), uuid4(), uuid4()
    hashed = PasswordHasher().hash(PASSWORD)
    with owner.begin() as connection:
        connection.execute(
            insert(users),
            [
                {"id": uid, "email": f"{uid}@example.test", "password_hash": hashed}
                for uid in (user, outsider)
            ],
        )
        connection.execute(insert(workspaces).values(id=scope, name="Synthetic calendar"))
        connection.execute(
            insert(memberships).values(user_id=user, workspace_id=scope, role="owner")
        )
    identity = IdentityService(runtime, timedelta(hours=12))
    api = FastAPI()
    register_problem_handlers(api)
    api.include_router(identity_router(identity, ORIGIN))
    api.include_router(calendar_event_router(identity, CalendarEventService(runtime), ORIGIN))
    api.include_router(reminder_router(identity, ReminderService(runtime), ORIGIN))
    url = f"/api/v1/workspaces/{scope}/calendar/events"
    period = {"start": "2026-03-08T05:00:00Z", "end": "2026-03-09T04:00:00Z"}
    original = {
        "title": "Synthetic overnight event",
        "starts_at": "2026-03-07T23:00:00-05:00",
        "ends_at": "2026-03-08T04:00:00-04:00",
    }

    try:
        with TestClient(api, base_url=ORIGIN) as left, TestClient(api, base_url=ORIGIN) as right:
            assert left.get(url, params=period).status_code == 401
            for client, uid in ((left, user), (right, outsider)):
                assert (
                    client.post(
                        "/api/v1/session",
                        headers={"Origin": ORIGIN},
                        json={"email": f"{uid}@example.test", "password": PASSWORD},
                    ).status_code
                    == 204
                )
            auth = {
                "Origin": ORIGIN,
                "X-CSRF-Token": left.get("/api/v1/session").json()["csrf_token"],
            }
            headers = {**auth, "Idempotency-Key": str(uuid4())}
            assert (
                left.post(url, json=original, headers={"Idempotency-Key": str(uuid4())}).status_code
                == 403
            )
            assert (
                left.post(
                    url, json={**original, "ends_at": original["starts_at"]}, headers=headers
                ).status_code
                == 422
            )
            created = left.post(url, json=original, headers=headers)
            assert created.status_code == 201
            assert created.headers["ETag"] == '"1"'
            event = created.json()
            assert event["starts_at"] == "2026-03-08T04:00:00Z"
            assert left.post(url, json=original, headers=headers).json() == event
            assert (
                left.post(
                    url, json={**original, "title": "Other event"}, headers=headers
                ).status_code
                == 409
            )

            next_event = {
                "title": "Synthetic edge",
                "starts_at": period["end"],
                "ends_at": "2026-03-09T05:00:00Z",
            }
            assert (
                left.post(
                    url, json=next_event, headers={**auth, "Idempotency-Key": str(uuid4())}
                ).status_code
                == 201
            )
            assert left.get(url, params=period).json()["items"] == [event]
            assert right.get(url, params=period).status_code == 404
            full: dict[str, str | int] = {
                "start": period["start"],
                "end": "2026-03-10T04:00:00Z",
                "limit": 1,
            }
            first = left.get(url, params=full).json()
            assert first == {"items": [event], "next_cursor": event["id"]}
            second = left.get(url, params={**full, "after": first["next_cursor"]}).json()
            assert (
                second["next_cursor"] is None and second["items"][0]["title"] == next_event["title"]
            )

            event_url = f"{url}/{event['id']}"
            change = {
                **original,
                "starts_at": "2026-03-10T13:00:00Z",
                "ends_at": "2026-03-10T14:00:00Z",
            }
            assert left.patch(event_url, json=change, headers=auth).status_code == 428
            changed = left.patch(event_url, json=change, headers={**auth, "If-Match": '"1"'})
            assert changed.status_code == 200 and changed.headers["ETag"] == '"2"'
            assert (
                left.patch(
                    event_url, json=original, headers={**auth, "If-Match": '"1"'}
                ).status_code
                == 409
            )
            assert left.post(url, json=original, headers=headers).json() == changed.json()
            assert left.get(url, params=period).json()["items"] == []

            recurring = {
                "title": "Synthetic series",
                "starts_at": "2027-03-13T14:00:00Z",
                "ends_at": "2027-03-13T15:00:00Z",
                "recurrence": {
                    "rrule": "FREQ=DAILY",
                    "time_zone": "America/New_York",
                    "until": "2027-03-14",
                },
            }
            recurring_headers = {**auth, "Idempotency-Key": str(uuid4())}
            series_response = left.post(url, json=recurring, headers=recurring_headers)
            assert series_response.status_code == 201
            series = series_response.json()
            assert left.post(url, json=recurring, headers=recurring_headers).json() == series
            window = {"start": "2027-03-13T00:00:00Z", "end": "2027-03-16T00:00:00Z"}
            first = left.get(url, params={**window, "limit": 1}).json()
            assert first["items"][0]["starts_at"] == "2027-03-13T14:00:00Z"
            second = left.get(
                url, params={**window, "limit": 1, "after": first["next_cursor"]}
            ).json()
            occurrence = second["items"][0]
            assert occurrence["series"]["id"] == series["id"]
            assert occurrence["starts_at"] == "2027-03-14T13:00:00Z"
            assert occurrence["ends_at"] == "2027-03-14T14:00:00Z"
            assert second["next_cursor"] is None
            assert (
                left.get(url, params={**window, "after": f"{series['id']},invalid"}).status_code
                == 400
            )
            renamed = left.patch(
                f"{url}/{series['id']}",
                json={**recurring, "title": "Renamed series"},
                headers={**auth, "If-Match": '"1"'},
            )
            assert renamed.status_code == 200 and renamed.headers["ETag"] == '"2"'
            occurrences = left.get(url, params=window).json()["items"]
            assert [item["title"] for item in occurrences] == ["Renamed series", "Renamed series"]
            assert [item["id"] for item in occurrences] == [
                first["items"][0]["id"],
                occurrence["id"],
            ]

            exception_url = f"{url}/{series['id']}/occurrence"
            original_slot = occurrences[0]["series"]["original_starts_at"]
            replacement = {
                "title": "Moved before the series",
                "starts_at": "2027-03-12T14:00:00Z",
                "ends_at": "2027-03-12T15:00:00Z",
            }
            move = {"original_starts_at": original_slot, "replacement": replacement}
            match = {**auth, "If-Match": '"2"'}
            invalid = left.patch(
                exception_url,
                headers=match,
                json={**move, "original_starts_at": "2027-03-13T14:01:00Z"},
            )
            assert invalid.status_code == 404
            moved = left.patch(exception_url, headers=match, json=move)
            assert moved.status_code == 200 and moved.headers["ETag"] == '"3"'
            assert left.patch(exception_url, headers=match, json=move).status_code == 409
            assert (
                right.patch(
                    exception_url,
                    headers={
                        "Origin": ORIGIN,
                        "X-CSRF-Token": right.get("/api/v1/session").json()["csrf_token"],
                        "If-Match": '"3"',
                    },
                    json=move,
                ).status_code
                == 404
            )
            assert [item["id"] for item in left.get(url, params=window).json()["items"]] == [
                occurrences[1]["id"]
            ]
            earlier = {"start": "2027-03-12T00:00:00Z", "end": "2027-03-13T00:00:00Z"}
            moved_instance = left.get(url, params=earlier).json()["items"]
            assert len(moved_instance) == 1
            assert moved_instance[0]["id"] == occurrences[0]["id"]
            assert moved_instance[0]["series"]["original_starts_at"] == original_slot
            assert moved_instance[0]["starts_at"] == replacement["starts_at"]
            assert moved_instance[0]["series"]["title"] == "Renamed series"

            skip = left.patch(
                exception_url,
                headers={**auth, "If-Match": '"3"'},
                json={"original_starts_at": original_slot, "replacement": None},
            )
            assert skip.status_code == 200 and skip.headers["ETag"] == '"4"'
            assert left.get(url, params=earlier).json()["items"] == []
            assert [item["id"] for item in left.get(url, params=window).json()["items"]] == [
                occurrences[1]["id"]
            ]

            split_input = {
                "title": "Original schedule",
                "starts_at": "2026-03-07T14:00:00Z",
                "ends_at": "2026-03-07T15:00:00Z",
                "recurrence": {
                    "rrule": "FREQ=DAILY",
                    "time_zone": "America/New_York",
                    "until": "2026-03-12",
                },
            }
            split_range = {"start": "2026-03-07T00:00:00Z", "end": "2026-03-13T00:00:00Z"}
            split_id = left.post(
                url, json=split_input, headers={**auth, "Idempotency-Key": str(uuid4())}
            ).json()["id"]
            original_days = [
                item
                for item in left.get(url, params=split_range).json()["items"]
                if item["series"] and item["series"]["id"] == split_id
            ]
            assert original_days[1]["starts_at"] == "2026-03-08T13:00:00Z"
            for version, item, override in (
                (1, original_days[2], None),
                (
                    2,
                    original_days[3],
                    {
                        "title": "Keep the move",
                        "starts_at": "2026-03-10T18:00:00Z",
                        "ends_at": "2026-03-10T19:00:00Z",
                    },
                ),
            ):
                assert (
                    left.patch(
                        f"{url}/{split_id}/occurrence",
                        headers={**auth, "If-Match": f'"{version}"'},
                        json={"original_starts_at": item["starts_at"], "replacement": override},
                    ).status_code
                    == 200
                )
            split_url = f"{url}/{split_id}/future"
            split_request = {
                "original_starts_at": original_days[1]["starts_at"],
                "replacement": {
                    **split_input,
                    "title": "Revised schedule",
                    "starts_at": "2026-03-08T12:00:00Z",
                    "ends_at": "2026-03-08T13:00:00Z",
                },
            }
            split_headers = {**auth, "If-Match": '"3"'}
            assert left.patch(split_url, json=split_request).status_code == 403
            invalid_split = left.patch(
                split_url,
                headers=split_headers,
                json={**split_request, "replacement": split_input},
            )
            assert invalid_split.status_code == 422
            split = left.patch(split_url, headers=split_headers, json=split_request)
            assert split.status_code == 200
            new_id = split.json()["id"]
            assert new_id != split_id
            assert (
                left.patch(split_url, headers=split_headers, json=split_request).status_code == 409
            )
            assert (
                left.patch(
                    f"{url}/{new_id}", json=split_input, headers={**auth, "If-Match": '"1"'}
                ).status_code
                == 422
            )
            after_split = [
                item
                for item in left.get(url, params=split_range).json()["items"]
                if item["series"] and item["series"]["id"] in {split_id, new_id}
            ]
            assert after_split[0]["id"] == original_days[0]["id"]
            assert [item["title"] for item in after_split] == [
                "Original schedule",
                "Revised schedule",
                "Keep the move",
                "Revised schedule",
                "Revised schedule",
            ]
            assert [item["starts_at"] for item in after_split] == [
                "2026-03-07T14:00:00Z",
                "2026-03-08T12:00:00Z",
                "2026-03-10T18:00:00Z",
                "2026-03-11T12:00:00Z",
                "2026-03-12T12:00:00Z",
            ]
            assert after_split[2]["series"]["original_starts_at"] == "2026-03-10T12:00:00Z"
            assert len({item["id"] for item in after_split}) == len(after_split)
            final_slot = "2026-03-11T12:00:00Z"
            end_series = left.patch(
                f"{url}/{new_id}/future",
                headers={**auth, "If-Match": '"1"'},
                json={
                    "original_starts_at": final_slot,
                    "replacement": {
                        "title": "Last meeting",
                        "starts_at": final_slot,
                        "ends_at": "2026-03-11T13:00:00Z",
                    },
                },
            )
            assert end_series.status_code == 200 and end_series.json()["recurrence"] is None
            last_days = {"start": "2026-03-11T00:00:00Z", "end": split_range["end"]}
            assert [item["title"] for item in left.get(url, params=last_days).json()["items"]] == [
                "Last meeting"
            ]

            now = datetime.now(UTC)
            first_day = now + timedelta(days=4)
            upcoming = {
                "title": "Synthetic reminder event",
                "starts_at": first_day.isoformat(),
                "ends_at": (first_day + timedelta(hours=1)).isoformat(),
                "recurrence": {"rrule": "FREQ=DAILY", "time_zone": "UTC"},
            }
            reminder_event = left.post(
                url,
                json=upcoming,
                headers={**auth, "Idempotency-Key": str(uuid4())},
            ).json()
            reminder_event_url = f"{url}/{reminder_event['id']}"
            reminder_url = f"{reminder_event_url}/reminder"
            original = {"original_starts_at": first_day.isoformat()}
            second_day = first_day + timedelta(days=1)
            second_occurrence = {"original_starts_at": second_day.isoformat()}
            assert right.get(reminder_url, params=original).status_code == 404
            assert left.get(reminder_url, params=original).json() == {"minutes_before": None}
            for occurrence in (original, second_occurrence):
                assert left.put(
                    reminder_url,
                    params=occurrence,
                    json={"minutes_before": 30},
                    headers=auth,
                ).json() == {"minutes_before": 30}
            moved_start = first_day + timedelta(hours=2)
            moved = left.patch(
                f"{reminder_event_url}/occurrence",
                headers={**auth, "If-Match": '"1"'},
                json={
                    **original,
                    "replacement": {
                        "title": "Moved reminder event",
                        "starts_at": moved_start.isoformat(),
                        "ends_at": (moved_start + timedelta(hours=1)).isoformat(),
                    },
                },
            )
            assert moved.status_code == 200
            second_split = left.patch(
                f"{reminder_event_url}/future",
                headers={**auth, "If-Match": '"2"'},
                json={
                    **second_occurrence,
                    "replacement": {
                        **upcoming,
                        "starts_at": (second_day + timedelta(hours=2)).isoformat(),
                        "ends_at": (second_day + timedelta(hours=3)).isoformat(),
                    },
                },
            )
            assert second_split.status_code == 200
            new_event_url = f"{url}/{second_split.json()['id']}"
            new_slot = {"original_starts_at": (second_day + timedelta(hours=2)).isoformat()}
            assert left.get(f"{new_event_url}/reminder", params=new_slot).json() == {
                "minutes_before": 30
            }
            skip_reminder = left.patch(
                f"{new_event_url}/occurrence",
                headers={**auth, "If-Match": '"1"'},
                json={**new_slot, "replacement": None},
            )
            assert skip_reminder.status_code == 200
            assert left.get(f"{new_event_url}/reminder", params=new_slot).status_code == 404

            with owner.begin() as connection:
                times = (
                    connection.execute(
                        select(event_reminders.c.scheduled_at).where(
                            event_reminders.c.workspace_id == scope
                        )
                    )
                    .scalars()
                    .all()
                )
                assert set(times) == {moved_start - timedelta(minutes=30), None}
                connection.execute(
                    update(event_reminders)
                    .where(
                        event_reminders.c.workspace_id == scope,
                        event_reminders.c.scheduled_at.is_not(None),
                    )
                    .values(scheduled_at=now - timedelta(minutes=1))
                )
            assert ReminderService(runtime).deliver() == 1
            assert ReminderService(runtime).deliver() == 0
            notifications = left.get(f"/api/v1/workspaces/{scope}/notifications").json()["items"]
            assert len(notifications) == 1
            assert notifications[0]["event_id"] == reminder_event["id"]
            assert notifications[0]["title"] == "Moved reminder event"
            assert notifications[0]["task_id"] is None

            standalone = {key: value for key, value in upcoming.items() if key != "recurrence"}
            standalone_id = left.post(
                url, json=standalone, headers={**auth, "Idempotency-Key": str(uuid4())}
            ).json()["id"]
            standalone_url = f"{url}/{standalone_id}"
            assert (
                left.put(
                    f"{standalone_url}/reminder",
                    json={"minutes_before": 0},
                    headers=auth,
                ).status_code
                == 200
            )
            assert (
                left.patch(
                    standalone_url,
                    json={
                        **standalone,
                        "starts_at": moved_start.isoformat(),
                        "ends_at": (moved_start + timedelta(hours=1)).isoformat(),
                    },
                    headers={**auth, "If-Match": '"1"'},
                ).status_code
                == 200
            )
            with owner.connect() as connection:
                scheduled = connection.execute(
                    select(event_reminders.c.scheduled_at).where(
                        event_reminders.c.event_id == UUID(standalone_id)
                    )
                ).scalar_one()
                assert scheduled == moved_start
            assert left.put(
                f"{standalone_url}/reminder",
                json={"minutes_before": None},
                headers=auth,
            ).json() == {"minutes_before": None}

            with owner.begin() as connection:
                connection.execute(
                    update(memberships).where(memberships.c.user_id == user).values(role="viewer")
                )
            assert left.get(url, params=period).status_code == 200
            assert (
                left.patch(event_url, json=change, headers={**auth, "If-Match": '"2"'}).status_code
                == 403
            )
    finally:
        with owner.begin() as connection:
            connection.execute(
                delete(event_reminders).where(event_reminders.c.workspace_id == scope)
            )
            connection.execute(
                delete(recurrence_exceptions).where(recurrence_exceptions.c.workspace_id == scope)
            )
            connection.execute(
                delete(calendar_events).where(calendar_events.c.workspace_id == scope)
            )
            connection.execute(delete(sessions).where(sessions.c.user_id.in_([user, outsider])))
            connection.execute(delete(memberships).where(memberships.c.workspace_id == scope))
            connection.execute(delete(workspaces).where(workspaces.c.id == scope))
            connection.execute(delete(users).where(users.c.id.in_([user, outsider])))
        runtime.dispose()
        owner.dispose()
