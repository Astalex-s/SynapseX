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
from synapsex.modules.notifications.reminders import ReminderService
from synapsex.modules.notifications.schema import task_reminders
from synapsex.modules.planning.router import reminder_router
from synapsex.modules.planning.schema import tasks

ORIGIN = "https://synapsex.test"
PASSWORD = "synthetic-only-reminder-test-password"


def test_due_reminders_are_delivered_once_to_the_recipient() -> None:
    owner_url = os.getenv("SYNAPSEX_TEST_MIGRATION_DATABASE_URL")
    runtime_url = os.getenv("SYNAPSEX_TEST_DATABASE_URL")
    if not owner_url or not runtime_url:
        pytest.skip("Set both connection URLs for an isolated, migrated test PostgreSQL")
    owner = create_engine(owner_url, hide_parameters=True)
    runtime = create_engine(runtime_url, hide_parameters=True)
    recipient, colleague, scope, task_id, completed_id = (uuid4() for _ in range(5))
    hashed = PasswordHasher().hash(PASSWORD)
    now = datetime.now(UTC)
    with owner.begin() as connection:
        connection.execute(
            insert(users),
            [
                {"id": uid, "email": f"{uid}@example.test", "password_hash": hashed}
                for uid in (recipient, colleague)
            ],
        )
        connection.execute(insert(workspaces).values(id=scope, name="Synthetic reminders"))
        connection.execute(
            insert(memberships),
            [
                {"workspace_id": scope, "user_id": uid, "role": "member"}
                for uid in (recipient, colleague)
            ],
        )
        connection.execute(
            insert(tasks),
            [
                {
                    "id": uid,
                    "workspace_id": scope,
                    "title": f"Fixture {index}",
                    "description": "",
                    "status": "open",
                    "version": 1,
                    "created_at": now,
                    "updated_at": now,
                }
                for index, uid in enumerate((task_id, completed_id))
            ],
        )
    api = FastAPI()
    identity = IdentityService(runtime, timedelta(hours=12))
    register_problem_handlers(api)
    api.include_router(identity_router(identity, ORIGIN))
    api.include_router(reminder_router(identity, ReminderService(runtime), ORIGIN))
    base = f"/api/v1/workspaces/{scope}"
    task_url = f"{base}/tasks/{task_id}/reminder"
    completed_url = f"{base}/tasks/{completed_id}/reminder"
    notification_url = f"{base}/notifications"
    future = (now + timedelta(hours=1)).isoformat()
    due = (now - timedelta(minutes=1)).isoformat()
    try:
        with TestClient(api, base_url=ORIGIN) as left, TestClient(api, base_url=ORIGIN) as right:
            assert left.get(notification_url).status_code == 401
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
            assert left.put(task_url, json={"scheduled_at": future}).status_code == 403
            assert (
                left.get(f"/api/v1/workspaces/{uuid4()}/tasks/{task_id}/reminder").status_code
                == 404
            )
            assert left.put(task_url, headers=auth, json={"scheduled_at": due}).status_code == 422
            for url in (task_url, completed_url):
                assert left.put(url, headers=auth, json={"scheduled_at": future}).status_code == 200
            assert ReminderService(runtime).deliver() == 0
            assert left.get(notification_url).json()["items"] == []
            assert right.get(task_url).json() == {"scheduled_at": None}

            # Move the test clock across the deadline by setting both fixture schedules in the past.
            with owner.begin() as connection:
                connection.execute(
                    update(task_reminders)
                    .where(
                        task_reminders.c.workspace_id == scope,
                    )
                    .values(scheduled_at=now - timedelta(minutes=1))
                )
                connection.execute(
                    update(tasks).where(tasks.c.id == completed_id).values(status="completed")
                )
            with ThreadPoolExecutor(max_workers=2) as workers:
                assert sum(workers.map(lambda _: ReminderService(runtime).deliver(), range(2))) == 2
            assert ReminderService(runtime).deliver() == 0
            delivered = left.get(notification_url).json()["items"]
            assert [item["task_id"] for item in delivered] == [str(task_id)]
            assert right.get(notification_url).json()["items"] == []
            retry = left.put(task_url, headers=auth, json={"scheduled_at": due})
            assert retry.status_code == 200
            assert ReminderService(runtime).deliver() == 0
            assert left.get(notification_url).json()["items"] == delivered
            assert (
                left.put(completed_url, headers=auth, json={"scheduled_at": future}).status_code
                == 409
            )
            assert left.put(task_url, headers=auth, json={"scheduled_at": None}).status_code == 200
            assert left.get(notification_url).json()["items"] == []
    finally:
        with owner.begin() as connection:
            connection.execute(delete(task_reminders).where(task_reminders.c.workspace_id == scope))
            connection.execute(delete(tasks).where(tasks.c.workspace_id == scope))
            connection.execute(
                delete(sessions).where(sessions.c.user_id.in_([recipient, colleague]))
            )
            connection.execute(delete(memberships).where(memberships.c.workspace_id == scope))
            connection.execute(delete(workspaces).where(workspaces.c.id == scope))
            connection.execute(delete(users).where(users.c.id.in_([recipient, colleague])))
        runtime.dispose()
        owner.dispose()
