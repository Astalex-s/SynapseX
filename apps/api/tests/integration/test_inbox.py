import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, insert, select, update
from sqlalchemy.exc import IntegrityError, ProgrammingError

from synapsex.api_contract import register_problem_handlers
from synapsex.identity.router import identity_router
from synapsex.identity.schema import memberships, sessions, users, workspaces
from synapsex.identity.service import IdentityService
from synapsex.modules.planning.inbox import InboxService
from synapsex.modules.planning.router import inbox_router, task_router
from synapsex.modules.planning.schema import inbox_creations, inbox_items, task_tags, tasks
from synapsex.modules.planning.tasks import TaskService

ORIGIN = "https://synapsex.test"
PASSWORD = "synthetic-only-inbox-test-password"


def test_postgresql_inbox_contract() -> None:
    owner_url = os.getenv("SYNAPSEX_TEST_MIGRATION_DATABASE_URL")
    runtime_url = os.getenv("SYNAPSEX_TEST_DATABASE_URL")
    if not owner_url or not runtime_url:
        pytest.skip("Set both connection URLs for an isolated, migrated test PostgreSQL")
    owner = create_engine(owner_url, hide_parameters=True)
    runtime = create_engine(runtime_url, hide_parameters=True)
    first, second, first_space, second_space = (uuid4() for _ in range(4))
    user_ids = [first, second]
    space_ids = [first_space, second_space]
    hashed = PasswordHasher().hash(PASSWORD)
    with owner.begin() as connection:
        for user, scope in zip(user_ids, space_ids, strict=True):
            connection.execute(
                insert(users).values(
                    id=user,
                    email=f"{user}@example.test",
                    password_hash=hashed,
                )
            )
            connection.execute(insert(workspaces).values(id=scope, name="Synthetic"))
            connection.execute(
                insert(memberships).values(
                    user_id=user,
                    workspace_id=scope,
                    role="owner",
                )
            )
    identity = IdentityService(runtime, timedelta(hours=12))
    api = FastAPI()
    register_problem_handlers(api)
    api.include_router(identity_router(identity, ORIGIN))
    api.include_router(inbox_router(identity, InboxService(runtime), ORIGIN))
    api.include_router(task_router(identity, TaskService(runtime), ORIGIN))

    try:
        with TestClient(api, base_url=ORIGIN) as left, TestClient(api, base_url=ORIGIN) as right:
            first_url = f"/api/v1/workspaces/{first_space}/inbox"
            second_url = f"/api/v1/workspaces/{second_space}/inbox"
            assert left.get(first_url).status_code == 401
            for client, user in [(left, first), (right, second)]:
                assert (
                    client.post(
                        "/api/v1/session",
                        headers={"Origin": ORIGIN},
                        json={
                            "email": f"{user}@example.test",
                            "password": PASSWORD,
                        },
                    ).status_code
                    == 204
                )
            csrf = left.get("/api/v1/session").json()["csrf_token"]
            key = str(uuid4())
            auth = {"Origin": ORIGIN, "X-CSRF-Token": csrf}
            headers = {**auth, "Idempotency-Key": key}
            payload = {"body": "Synthetic first item"}
            assert (
                left.post(first_url, json=payload, headers={"Idempotency-Key": key}).status_code
                == 403
            )
            rejected = left.post(first_url, json={"body": "\x00private-test"}, headers=headers)
            assert rejected.status_code == 422 and "private-test" not in rejected.text

            def submit() -> dict[str, object]:
                result = left.post(first_url, headers=headers, json=payload)
                assert result.status_code == 201
                assert result.headers["ETag"] == '"1"'
                assert result.headers["Cache-Control"] == "no-store"
                output: dict[str, object] = result.json()
                return output

            with ThreadPoolExecutor(max_workers=2) as pool:
                created, replay = list(pool.map(lambda _: submit(), range(2)))
            assert created == replay
            url = f"{first_url}/{created['id']}"
            assert left.get(first_url).json()["items"] == [created]
            assert right.get(url).status_code == 404
            foreign = right.get(f"{second_url}/{created['id']}")
            missing = right.get(f"{second_url}/{uuid4()}")
            assert foreign.status_code == missing.status_code == 404
            assert foreign.json()["code"] == missing.json()["code"] == "inbox_item_not_found"
            assert right.get(second_url).json()["items"] == []

            conflicting_key = left.post(first_url, headers=headers, json={"body": "Different"})
            assert conflicting_key.status_code == 409
            assert conflicting_key.json()["code"] == "idempotency_conflict"
            assert left.patch(url, headers=auth, json=payload).status_code == 428
            update_headers = {**auth, "If-Match": '"1"'}
            edited = left.patch(url, headers=update_headers, json={"body": "Updated"})
            assert edited.status_code == 200 and edited.headers["ETag"] == '"2"'
            stale = left.patch(url, headers=update_headers, json={"body": "Stale edit"})
            assert stale.status_code == 409
            assert stale.headers["content-type"] == "application/problem+json"
            assert stale.json()["code"] == "version_conflict"
            assert stale.json()["request_id"] == stale.headers["X-Request-ID"]
            assert left.get(url).json()["body"] == "Updated"
            assert submit() == created
            with owner.begin() as connection:
                # The original text receipts predate kind and must still replay.
                connection.execute(
                    update(inbox_creations)
                    .where(inbox_creations.c.idempotency_key == UUID(key))
                    .values(
                        response={name: value for name, value in created.items() if name != "kind"}
                    )
                )
            assert submit() == created

            next_item = left.post(
                first_url,
                headers={**auth, "Idempotency-Key": str(uuid4())},
                json={"body": "Second"},
            )
            assert next_item.status_code == 201
            page = left.get(first_url, params={"limit": 1}).json()
            assert page["items"] == [next_item.json()]
            assert left.get(
                first_url, params={"limit": 1, "cursor": page["next_cursor"]}
            ).json() == {
                "items": [edited.json()],
                "next_cursor": None,
            }
            assert right.get(second_url, params={"cursor": page["next_cursor"]}).status_code == 400
            assert left.get(first_url, params={"limit": 101}).status_code == 422

            conversion_url = f"{url}/task"
            response = left.post(conversion_url, headers=auth)
            assert response.status_code == 200
            task = response.json()
            assert task["source_inbox_id"] == created["id"] and task["title"] == "Updated"
            assert left.post(conversion_url, headers=auth).json() == task
            right_auth = {
                "Origin": ORIGIN,
                "X-CSRF-Token": right.get("/api/v1/session").json()["csrf_token"],
            }
            assert right.post(conversion_url, headers=right_auth).status_code == 404
            task_root = f"/api/v1/workspaces/{first_space}/tasks"
            task_url = f"{task_root}/{task['id']}"
            today = {"day": "2026-12-04"}
            assert left.get(f"{task_root}/today", params=today).json()["items"] == [task]
            assert right.get(f"{task_root}/today", params=today).status_code == 404
            future = left.patch(
                task_url, headers=update_headers, json={"status": "open", "due_date": "2026-12-05"}
            )
            assert future.status_code == 200
            assert left.get(f"{task_root}/today", params=today).json()["items"] == []
            completed = {"status": "completed", "due_date": "2026-12-04"}
            assert left.patch(task_url, headers=update_headers, json=completed).status_code == 409
            assert (
                left.patch(
                    task_url, headers={**auth, "If-Match": '"2"'}, json=completed
                ).status_code
                == 200
            )
            assert left.get(f"{task_root}/today", params=today).json()["items"] == []
            assert (
                len(
                    left.get(
                        f"{task_root}/today", params={**today, "include_completed": "true"}
                    ).json()["items"]
                )
                == 1
            )

            link_headers = {**auth, "Idempotency-Key": str(uuid4())}
            synthetic_url = "https://example.test/task?source=inbox"
            for bad in (
                "javascript:alert(1)",
                "https://user@example.test",
                "https://example.test/a b",
            ):
                failure = left.post(
                    first_url, headers=link_headers, json={"kind": "link", "body": bad}
                )
                assert failure.status_code == 422
            link = left.post(
                first_url, headers=link_headers, json={"kind": "link", "body": synthetic_url}
            )
            assert link.status_code == 201 and link.json()["kind"] == "link"
            assert (
                left.post(first_url, headers=link_headers, json={"body": synthetic_url}).status_code
                == 409
            )
            assert (
                left.patch(
                    link.headers["Location"],
                    headers=update_headers,
                    json={
                        "body": "javascript:alert(1)",
                    },
                ).status_code
                == 422
            )
            converted = left.post(link.headers["Location"] + "/task", headers=auth)
            assert converted.status_code == 200 and converted.json()["source_url"] == synthetic_url
            linked_task_id = converted.json()["id"]
            detail_url = f"{task_root}/{linked_task_id}"
            details = {
                "title": "New title",
                "description": "Revised description",
                "priority": "high",
                "estimate_seconds": 1800,
            }
            assert right.get(detail_url).status_code == 404
            assert (
                right.patch(f"{detail_url}/details", headers=right_auth, json=details).status_code
                == 404
            )
            assert (
                left.patch(
                    f"{detail_url}/details",
                    headers=update_headers,
                    json={
                        **details,
                        "estimate_seconds": 61,
                    },
                ).status_code
                == 422
            )
            changed_details = left.patch(
                f"{detail_url}/details", headers=update_headers, json=details
            )
            assert changed_details.status_code == 200
            assert changed_details.headers["ETag"] == '"2"'
            assert changed_details.json()["source_text"] == synthetic_url
            assert left.get(detail_url).json()["description"] == "Revised description"
            assert (
                left.patch(
                    f"{detail_url}/details", headers=update_headers, json=details
                ).status_code
                == 409
            )

            foreign_source = right.post(
                second_url, headers={**right_auth, "Idempotency-Key": str(uuid4())}, json=payload
            )
            foreign_task = right.post(
                foreign_source.headers["Location"] + "/task", headers=right_auth
            )
            assert foreign_task.status_code == 200
            version_two = {**auth, "If-Match": '"2"'}
            bad_parent = left.patch(
                f"{detail_url}/details",
                headers=version_two,
                json={
                    **details,
                    "parent_id": foreign_task.json()["id"],
                },
            )
            assert (
                bad_parent.status_code == 422 and bad_parent.json()["code"] == "invalid_task_parent"
            )
            organized = left.patch(
                f"{detail_url}/details",
                headers=version_two,
                json={
                    **details,
                    "start_date": "2026-12-05",
                    "tags": [" Work ", "work", "Design"],
                },
            )
            assert organized.status_code == 200 and organized.json()["tags"] == ["design", "work"]
            assert not left.get(f"{task_root}/today", params=today).json()["items"]
            filtered = left.get(
                f"{task_root}/today",
                params={
                    "day": "2026-12-05",
                    "priority": "high",
                    "tag": "WORK",
                },
            )
            assert filtered.json()["items"] == [organized.json()]
            assert not left.get(
                f"{task_root}/today",
                params={
                    "day": "2026-12-05",
                    "priority": "low",
                    "tag": "WORK",
                },
            ).json()["items"]

            def reparent(pair: tuple[str, str]) -> int:
                child, parent = pair
                return left.patch(
                    f"{task_root}/{child}/details",
                    headers={
                        **auth,
                        "If-Match": '"3"',
                    },
                    json={**details, "parent_id": parent},
                ).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(
                    pool.map(
                        reparent,
                        [
                            (task["id"], linked_task_id),
                            (linked_task_id, task["id"]),
                        ],
                    )
                )
            assert sorted(outcomes) == [200, 422]
            assert (
                len(
                    [
                        item
                        for item in (left.get(task_url).json(), left.get(detail_url).json())
                        if item["parent_id"] is not None
                    ]
                )
                == 1
            )
            options = left.get(f"{task_root}/options", params={"limit": 1})
            assert options.status_code == 200
            assert len(options.json()["items"]) == 1 and options.json()["next_cursor"]

            first_task = left.get(task_url).json()
            second_task = left.get(detail_url).json()
            selection = [
                {"id": item["id"], "version": item["version"]} for item in (first_task, second_task)
            ]
            bulk = f"{task_root}/bulk"
            for sort in ("newest", "due", "title"):
                page_one = left.get(task_root, params={"sort": sort, "limit": 1}).json()
                page_two = left.get(
                    task_root,
                    params={
                        "sort": sort,
                        "limit": 1,
                        "after": page_one["next_cursor"],
                    },
                ).json()
                assert {page_one["items"][0]["id"], page_two["items"][0]["id"]} == {
                    first_task["id"],
                    second_task["id"],
                }
                assert page_two["next_cursor"] is None
            due_first = left.get(task_root, params={"sort": "due", "limit": 1}).json()
            assert due_first["items"][0]["id"] == first_task["id"]
            stale_batch = left.post(
                bulk,
                headers=auth,
                json={
                    "action": "archive",
                    "items": [selection[0], {**selection[1], "version": 1}],
                },
            )
            assert stale_batch.status_code == 409
            assert left.get(task_url).json() == first_task
            foreign_batch = left.post(
                bulk,
                headers=auth,
                json={
                    "action": "archive",
                    "items": [selection[0], {"id": foreign_task.json()["id"], "version": 1}],
                },
            )
            assert foreign_batch.status_code == 404
            assert left.get(detail_url).json() == second_task
            assert left.post(
                bulk, headers=auth, json={"action": "archive", "items": selection}
            ).json() == {"changed": 2}
            assert not left.get(task_root).json()["items"]
            assert not left.get(
                f"{task_root}/today",
                params={
                    "day": "2026-12-05",
                    "include_completed": True,
                },
            ).json()["items"]
            archived = left.get(task_root, params={"archived": True}).json()["items"]
            source = left.post(conversion_url, headers=auth).json()
            assert source["id"] == first_task["id"] and source["archived_at"]
            selected = [{"id": item["id"], "version": item["version"]} for item in archived]
            assert (
                left.post(
                    bulk, headers=auth, json={"action": "complete", "items": selected}
                ).status_code
                == 409
            )
            assert left.post(
                bulk, headers=auth, json={"action": "restore", "items": selected}
            ).json() == {"changed": 2}
            restored = left.get(task_root).json()["items"]
            assert {item["id"]: item["status"] for item in restored} == {
                item["id"]: item["status"] for item in (first_task, second_task)
            }
            assert left.post(
                bulk,
                headers=auth,
                json={
                    "action": "reopen",
                    "items": [{"id": item["id"], "version": item["version"]} for item in restored],
                },
            ).json() == {"changed": 1}

            upcoming_url = f"{task_root}/upcoming"
            anchor_day = date(2090, 1, 1)
            tomorrow, later = date(2090, 1, 2), date(2090, 1, 5)
            now = datetime.now(UTC)
            soon_id, later_id, foreign_id = uuid4(), uuid4(), uuid4()
            with owner.begin() as connection:
                for task_id, scope, start, due, status, archived in [
                    (soon_id, first_space, tomorrow, later, "open", None),
                    (later_id, first_space, anchor_day, later, "open", None),
                    (foreign_id, second_space, None, tomorrow, "open", None),
                    (uuid4(), first_space, tomorrow, None, "completed", None),
                    (uuid4(), first_space, tomorrow, None, "open", now),
                    (uuid4(), first_space, None, anchor_day, "open", None),
                ]:
                    connection.execute(
                        insert(tasks).values(
                            id=task_id,
                            workspace_id=scope,
                            title="Synthetic upcoming task",
                            description="",
                            status=status,
                            start_date=start,
                            due_date=due,
                            archived_at=archived,
                            version=1,
                            created_at=now,
                            updated_at=now,
                        )
                    )

            page_params: dict[str, str | int] = {"day": str(anchor_day), "limit": 1}
            page_one_response = left.get(upcoming_url, params=page_params)
            assert page_one_response.headers["Cache-Control"] == "no-store"
            page_one = page_one_response.json()
            assert [item["id"] for item in page_one["items"]] == [str(soon_id)]
            assert page_one["next_cursor"] == str(soon_id)
            page_two = left.get(
                upcoming_url, params={**page_params, "after": page_one["next_cursor"]}
            ).json()
            assert [item["id"] for item in page_two["items"]] == [str(later_id)]
            assert page_two["next_cursor"] is None
            assert right.get(upcoming_url, params=page_params).status_code == 404
            assert (
                left.get(upcoming_url, params={**page_params, "after": str(foreign_id)}).status_code
                == 400
            )
            moved = left.patch(
                f"{task_root}/{later_id}",
                headers={**auth, "If-Match": '"1"'},
                json={"status": "open", "due_date": str(anchor_day)},
            )
            assert moved.status_code == 200
            stale_move = left.patch(
                f"{task_root}/{later_id}",
                headers={**auth, "If-Match": '"1"'},
                json={"status": "open", "due_date": str(later)},
            )
            assert stale_move.status_code == 409
            assert left.get(upcoming_url, params=page_params).json()["next_cursor"] is None

            calendar_url = f"{task_root}/calendar"
            bounds = {"start": str(anchor_day), "end": str(later)}
            calendar_response = left.get(calendar_url, params={**bounds, "limit": 1})
            assert calendar_response.headers["Cache-Control"] == "no-store"
            ids: list[str] = []
            calendar_page = calendar_response.json()
            while True:
                ids.extend(item["id"] for item in calendar_page["items"])
                if calendar_page["next_cursor"] is None:
                    break
                assert len(ids) < 5
                calendar_page = left.get(
                    calendar_url,
                    params={**bounds, "limit": 1, "after": calendar_page["next_cursor"]},
                ).json()
            assert len(ids) == len(set(ids)) == 4
            assert {str(soon_id), str(later_id)} <= set(ids)
            assert str(foreign_id) not in ids
            due_only = left.get(calendar_url, params={"start": str(later), "end": "2090-01-06"})
            assert [item["id"] for item in due_only.json()["items"]] == [str(soon_id)]
            assert right.get(calendar_url, params=bounds).status_code == 404
            assert (
                left.get(calendar_url, params={**bounds, "end": str(anchor_day)}).status_code == 422
            )
            assert left.get(calendar_url, params={**bounds, "end": "2090-03-01"}).status_code == 422

            with owner.begin() as connection:
                connection.execute(
                    update(memberships)
                    .where(
                        memberships.c.user_id == first,
                    )
                    .values(role="viewer")
                )
            assert left.get(url).status_code == 200
            assert left.post(first_url, headers=headers, json=payload).status_code == 403
            assert left.patch(url, headers=update_headers, json=payload).status_code == 403

        with pytest.raises(ProgrammingError, match="permission denied"):
            with runtime.begin() as connection:
                connection.execute(
                    delete(inbox_items).where(inbox_items.c.workspace_id == first_space)
                )
        with pytest.raises(IntegrityError, match="fk_inbox_creation_item"):
            with owner.begin() as connection:
                item_id = connection.execute(
                    select(inbox_items.c.id)
                    .where(inbox_items.c.workspace_id == first_space)
                    .limit(1)
                ).scalar_one()
                connection.execute(
                    insert(inbox_creations).values(
                        workspace_id=second_space,
                        actor_id=second,
                        idempotency_key=uuid4(),
                        item_id=item_id,
                        body_digest=bytes(32),
                        response={},
                    )
                )
    finally:
        with owner.begin() as connection:
            connection.execute(delete(task_tags).where(task_tags.c.workspace_id.in_(space_ids)))
            connection.execute(delete(tasks).where(tasks.c.workspace_id.in_(space_ids)))
            connection.execute(
                delete(inbox_creations).where(inbox_creations.c.workspace_id.in_(space_ids))
            )
            connection.execute(delete(inbox_items).where(inbox_items.c.workspace_id.in_(space_ids)))
            connection.execute(delete(sessions).where(sessions.c.user_id.in_(user_ids)))
            connection.execute(delete(memberships).where(memberships.c.user_id.in_(user_ids)))
            connection.execute(delete(workspaces).where(workspaces.c.id.in_(space_ids)))
            connection.execute(delete(users).where(users.c.id.in_(user_ids)))
        runtime.dispose()
        owner.dispose()
