import os
from datetime import timedelta
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, insert

from synapsex.api_contract import register_problem_handlers
from synapsex.identity.router import identity_router
from synapsex.identity.schema import memberships, sessions, users, workspaces
from synapsex.identity.service import IdentityService
from synapsex.modules.crm.orders import OrderService
from synapsex.modules.crm.router import order_router
from synapsex.modules.crm.schema import order_status_history, orders

ORIGIN = "https://synapsex.test"
PASSWORD = "synthetic-only-order-test-password"


def test_order_versions_status_history_and_workspace_scope() -> None:
    owner_url = os.getenv("SYNAPSEX_TEST_MIGRATION_DATABASE_URL")
    runtime_url = os.getenv("SYNAPSEX_TEST_DATABASE_URL")
    if not owner_url or not runtime_url:
        pytest.skip("Set connection URLs for an isolated, migrated test PostgreSQL")
    owner = create_engine(owner_url, hide_parameters=True)
    runtime = create_engine(runtime_url, hide_parameters=True)
    left_id, right_id, left_space, right_space = (uuid4() for _ in range(4))
    hashed = PasswordHasher().hash(PASSWORD)
    spaces = [left_space, right_space]
    actors = [left_id, right_id]
    with owner.begin() as connection:
        connection.execute(
            insert(users),
            [
                {"id": actor, "email": f"{actor}@example.test", "password_hash": hashed}
                for actor in actors
            ],
        )
        connection.execute(
            insert(workspaces), [{"id": scope, "name": "Synthetic CRM"} for scope in spaces]
        )
        connection.execute(
            insert(memberships),
            [
                {"workspace_id": scope, "user_id": actor, "role": "owner"}
                for scope, actor in zip(spaces, actors, strict=True)
            ],
        )
    identity = IdentityService(runtime, timedelta(hours=12))
    api = FastAPI()
    register_problem_handlers(api)
    api.include_router(identity_router(identity, ORIGIN))
    api.include_router(order_router(identity, OrderService(runtime), ORIGIN))
    url = f"/api/v1/workspaces/{left_space}/orders"
    other_url = f"/api/v1/workspaces/{right_space}/orders"
    order_id = uuid4()
    payload = {"title": "Synthetic 100% order", "platform": "Kwork", "quoted_amount": "1200.035"}
    try:
        with TestClient(api, base_url=ORIGIN) as left, TestClient(api, base_url=ORIGIN) as right:
            assert left.get(url).status_code == 401
            for client, actor in zip((left, right), actors, strict=True):
                assert (
                    client.post(
                        "/api/v1/session",
                        headers={"Origin": ORIGIN},
                        json={
                            "email": f"{actor}@example.test",
                            "password": PASSWORD,
                        },
                    ).status_code
                    == 204
                )
            auth = {
                "Origin": ORIGIN,
                "X-CSRF-Token": left.get("/api/v1/session").json()["csrf_token"],
            }
            key = {"Idempotency-Key": str(order_id)}
            assert left.post(url, json=payload, headers=key).status_code == 403
            for invalid in (
                {"quoted_amount": 12.5},
                {"commission": "-1"},
                {"source_url": "javascript:alert(1)"},
            ):
                assert (
                    left.post(url, json={**payload, **invalid}, headers={**auth, **key}).status_code
                    == 422
                )
            created = left.post(url, json=payload, headers={**auth, **key})
            assert created.status_code == 201 and created.headers["ETag"] == '"1"'
            assert left.post(url, json=payload, headers={**auth, **key}).json() == created.json()
            assert right.get(url).status_code == 404
            assert right.get(f"{other_url}/{order_id}").status_code == 404
            assert right.get(other_url).json()["items"] == []
            order_url = f"{url}/{order_id}"
            change = {**payload, "status": "in_progress"}
            assert left.patch(order_url, json=change, headers=auth).status_code == 428
            assert (
                left.patch(order_url, json=change, headers={**auth, "If-Match": '"1"'}).status_code
                == 200
            )
            assert (
                left.patch(order_url, json=payload, headers={**auth, "If-Match": '"1"'}).status_code
                == 409
            )
            assert (
                left.patch(order_url, json=change, headers={**auth, "If-Match": '"2"'}).headers[
                    "ETag"
                ]
                == '"2"'
            )
            filtered = left.get(
                url, params={"search": "%", "status": "in_progress", "platform": "Kwork"}
            ).json()
            assert [item["id"] for item in filtered["items"]] == [str(order_id)]
            assert left.get(url, params={"status": "new"}).json()["items"] == []
            transitions = left.get(f"{order_url}/history", params={"limit": 1}).json()
            assert transitions["items"][0]["previous_status"] == "new"
            assert transitions["items"][0]["status"] == "in_progress"
            previous = left.get(
                f"{order_url}/history", params={"after": transitions["next_cursor"]}
            ).json()
            assert previous["items"][0]["status"] == "new"
            assert previous["next_cursor"] is None
    finally:
        with owner.begin() as connection:
            connection.execute(
                delete(order_status_history).where(order_status_history.c.workspace_id.in_(spaces))
            )
            connection.execute(delete(orders).where(orders.c.workspace_id.in_(spaces)))
            connection.execute(delete(sessions).where(sessions.c.user_id.in_(actors)))
            connection.execute(delete(memberships).where(memberships.c.workspace_id.in_(spaces)))
            connection.execute(delete(workspaces).where(workspaces.c.id.in_(spaces)))
            connection.execute(delete(users).where(users.c.id.in_(actors)))
        runtime.dispose()
        owner.dispose()
