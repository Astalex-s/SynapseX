import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, insert, update

from synapsex.api_contract import register_problem_handlers
from synapsex.identity.router import identity_router
from synapsex.identity.schema import memberships, sessions, users, workspaces
from synapsex.identity.service import IdentityService
from synapsex.modules.planning.focus import FocusService
from synapsex.modules.planning.router import focus_router
from synapsex.modules.planning.schema import focus_corrections, focus_sessions, tasks

ORIGIN = "https://synapsex.test"
PASSWORD = "synthetic-only-focus-test-password"


def test_personal_focus_timer_uses_server_clock_and_survives_reload() -> None:
    owner_url = os.getenv("SYNAPSEX_TEST_MIGRATION_DATABASE_URL")
    runtime_url = os.getenv("SYNAPSEX_TEST_DATABASE_URL")
    if not owner_url or not runtime_url:
        pytest.skip("Set both connection URLs for an isolated, migrated test PostgreSQL")
    owner = create_engine(owner_url, hide_parameters=True)
    runtime = create_engine(runtime_url, hide_parameters=True)
    recipient, colleague, scope, task_id = (uuid4() for _ in range(4))
    hashed = PasswordHasher().hash(PASSWORD)
    past = datetime.now(UTC) - timedelta(minutes=5)
    with owner.begin() as connection:
        connection.execute(
            insert(users),
            [
                {"id": uid, "email": f"{uid}@example.test", "password_hash": hashed}
                for uid in (recipient, colleague)
            ],
        )
        connection.execute(insert(workspaces).values(id=scope, name="Synthetic focus"))
        connection.execute(
            insert(memberships),
            [
                {"workspace_id": scope, "user_id": uid, "role": "member"}
                for uid in (recipient, colleague)
            ],
        )
        connection.execute(
            insert(tasks).values(
                id=task_id,
                workspace_id=scope,
                title="Synthetic task",
                description="",
                status="open",
                version=1,
                created_at=past,
                updated_at=past,
            )
        )
    api = FastAPI()
    identity = IdentityService(runtime, timedelta(hours=12))
    register_problem_handlers(api)
    api.include_router(identity_router(identity, ORIGIN))
    api.include_router(focus_router(identity, FocusService(runtime), ORIGIN))
    base = f"/api/v1/workspaces/{scope}/focus"
    key = uuid4()
    url = f"{base}/{key}"
    start = {"kind": "focus", "minutes": 1, "task_id": str(task_id)}
    try:
        with TestClient(api, base_url=ORIGIN) as left, TestClient(api, base_url=ORIGIN) as right:
            assert left.get(base).status_code == 401
            for client, uid in ((left, recipient), (right, colleague)):
                assert (
                    client.post(
                        "/api/v1/session",
                        headers={"Origin": ORIGIN},
                        json={
                            "email": f"{uid}@example.test",
                            "password": PASSWORD,
                        },
                    ).status_code
                    == 204
                )
            auth = {
                "Origin": ORIGIN,
                "X-CSRF-Token": left.get("/api/v1/session").json()["csrf_token"],
            }
            headers = {**auth, "Idempotency-Key": str(key)}
            assert (
                left.post(base, json=start, headers={"Idempotency-Key": str(key)}).status_code
                == 403
            )
            assert left.get(base).json() is None
            assert left.post(base, json={**start, "minutes": 0}, headers=headers).status_code == 422
            with ThreadPoolExecutor(max_workers=2) as workers:
                results = list(
                    workers.map(lambda _: left.post(base, json=start, headers=headers), range(2))
                )
            assert [response.status_code for response in results] == [201, 201]
            assert {response.json()["id"] for response in results} == {str(key)}
            assert left.get(base).json()["task_title"] == "Synthetic task"
            assert right.get(base).json() is None
            right_auth = {
                "Origin": ORIGIN,
                "X-CSRF-Token": right.get("/api/v1/session").json()["csrf_token"],
            }
            assert (
                right.patch(
                    url, json={"action": "pause"}, headers={**right_auth, "If-Match": '"1"'}
                ).status_code
                == 404
            )
            assert (
                left.post(
                    base, json=start, headers={**auth, "Idempotency-Key": str(uuid4())}
                ).status_code
                == 409
            )
            with owner.begin() as connection:
                connection.execute(
                    update(focus_sessions)
                    .where(focus_sessions.c.id == key)
                    .values(
                        started_at=past,
                        active_since=datetime.now(UTC) - timedelta(seconds=12),
                    )
                )
            paused = left.patch(url, json={"action": "pause"}, headers={**auth, "If-Match": '"1"'})
            assert paused.status_code == 200 and paused.headers["ETag"] == '"2"'
            assert paused.json()["status"] == "paused"
            assert (
                left.patch(
                    f"{url}/corrections",
                    json={"seconds": 50},
                    headers={**auth, "If-Match": '"2"'},
                ).status_code
                == 409
            )
            assert 12_000 <= paused.json()["elapsed_ms"] < 15_000
            assert left.get(base).json() == paused.json()
            assert (
                left.patch(
                    url, json={"action": "resume"}, headers={**auth, "If-Match": '"1"'}
                ).status_code
                == 409
            )
            resumed = left.patch(
                url, json={"action": "resume"}, headers={**auth, "If-Match": '"2"'}
            )
            assert resumed.json()["elapsed_ms"] == paused.json()["elapsed_ms"]
            assert resumed.json()["status"] == "running"
            assert (
                left.patch(
                    url, json={"action": "finish"}, headers={**auth, "If-Match": '"3"'}
                ).json()["status"]
                == "finished"
            )

            next_key = uuid4()
            break_input = {"kind": "break", "minutes": 1}
            assert (
                left.post(
                    base, json=break_input, headers={**auth, "Idempotency-Key": str(next_key)}
                ).status_code
                == 201
            )
            with owner.begin() as connection:
                connection.execute(
                    update(focus_sessions)
                    .where(focus_sessions.c.id == next_key)
                    .values(
                        started_at=past,
                        active_since=past,
                    )
                )
            expired = left.get(base).json()
            assert expired["status"] == "finished" and expired["elapsed_ms"] == 60_000
            assert str(next_key) in [
                item["id"] for item in left.get(f"{base}/history").json()["items"]
            ]
            corrections_url = f"{base}/{next_key}/corrections"
            correction_headers = {**auth, "If-Match": '"1"'}
            assert right.get(corrections_url).status_code == 404
            assert right.get(f"{base}/history").json()["items"] == []
            assert (
                left.patch(
                    corrections_url, json={"seconds": 80}, headers=correction_headers
                ).status_code
                == 200
            )
            assert (
                left.patch(
                    corrections_url, json={"seconds": 80}, headers=correction_headers
                ).headers["ETag"]
                == '"2"'
            )
            assert (
                left.patch(
                    corrections_url, json={"seconds": 81}, headers=correction_headers
                ).status_code
                == 409
            )
            corrected = left.get(f"{base}/{next_key}").json()
            assert corrected["corrected_seconds"] == 80 and corrected["elapsed_ms"] == 60_000
            assert (
                left.patch(
                    corrections_url,
                    json={"seconds": 0},
                    headers={**auth, "If-Match": '"2"'},
                ).status_code
                == 200
            )
            journal = left.get(corrections_url, params={"limit": 1}).json()
            assert journal["next_cursor"] == 3
            assert journal["items"][0]["previous_ms"] == 80_000
            assert journal["items"][0]["corrected_seconds"] == 0
            previous = left.get(corrections_url, params={"after": journal["next_cursor"]}).json()
            assert len(previous["items"]) == 1
            assert previous["items"][0]["previous_ms"] == 60_000
            assert previous["items"][0]["corrected_seconds"] == 80
            first = left.get(f"{base}/history", params={"limit": 1}).json()
            second = left.get(f"{base}/history", params={"after": first["next_cursor"]}).json()
            assert {first["items"][0]["id"], second["items"][0]["id"]} == {str(key), str(next_key)}
            assert (
                left.post(
                    base, json=start, headers={**auth, "Idempotency-Key": str(uuid4())}
                ).status_code
                == 201
            )
    finally:
        with owner.begin() as connection:
            connection.execute(
                delete(focus_corrections).where(focus_corrections.c.workspace_id == scope)
            )
            connection.execute(delete(focus_sessions).where(focus_sessions.c.workspace_id == scope))
            connection.execute(delete(tasks).where(tasks.c.workspace_id == scope))
            connection.execute(
                delete(sessions).where(sessions.c.user_id.in_([recipient, colleague]))
            )
            connection.execute(delete(memberships).where(memberships.c.workspace_id == scope))
            connection.execute(delete(workspaces).where(workspaces.c.id == scope))
            connection.execute(delete(users).where(users.c.id.in_([recipient, colleague])))
        runtime.dispose()
        owner.dispose()
