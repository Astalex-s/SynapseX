import os
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, insert, select, update
from sqlalchemy.exc import ProgrammingError

from synapsex.identity.credentials import token_digest
from synapsex.identity.router import COOKIE_NAME, identity_router
from synapsex.identity.schema import memberships, sessions, users, workspaces
from synapsex.identity.service import IdentityService

ORIGIN = "https://synapsex.test"
PASSWORD = "synthetic-only-test-password"


def test_session_and_workspace_isolation() -> None:
    owner_url = os.getenv("SYNAPSEX_TEST_MIGRATION_DATABASE_URL")
    runtime_url = os.getenv("SYNAPSEX_TEST_DATABASE_URL")
    if not owner_url or not runtime_url:
        pytest.skip("Set both connection URLs for an isolated, migrated test PostgreSQL")

    owner = create_engine(owner_url, hide_parameters=True)
    runtime = create_engine(runtime_url, hide_parameters=True)
    first_user, second_user = uuid4(), uuid4()
    first_space, second_space = uuid4(), uuid4()
    first_email, second_email = f"{first_user}@example.test", f"{second_user}@example.test"
    password_hash = PasswordHasher().hash(PASSWORD)
    with owner.begin() as connection:
        connection.execute(
            insert(users),
            [
                {"id": first_user, "email": first_email, "password_hash": password_hash},
                {"id": second_user, "email": second_email, "password_hash": password_hash},
            ],
        )
        connection.execute(
            insert(workspaces),
            [
                {"id": first_space, "name": "First synthetic workspace"},
                {"id": second_space, "name": "Second synthetic workspace"},
            ],
        )
        connection.execute(
            insert(memberships),
            [
                {"user_id": first_user, "workspace_id": first_space, "role": "owner"},
                {"user_id": second_user, "workspace_id": second_space, "role": "viewer"},
            ],
        )

    try:
        api = FastAPI()
        api.include_router(identity_router(IdentityService(runtime, timedelta(hours=12)), ORIGIN))
        origin = {"Origin": ORIGIN}
        with TestClient(api, base_url=ORIGIN) as first, TestClient(api, base_url=ORIGIN) as second:
            login = {"email": first_email.upper(), "password": PASSWORD}
            assert first.get("/api/v1/workspaces").status_code == 401
            assert first.post("/api/v1/session", json=login).status_code == 403
            assert (
                first.post(
                    "/api/v1/session", headers=origin, json={**login, "password": "wrong"}
                ).status_code
                == 401
            )
            response = first.post("/api/v1/session", headers=origin, json=login)
            assert response.status_code == 204
            assert all(
                flag in response.headers["Set-Cookie"]
                for flag in ("Secure", "HttpOnly", "SameSite=lax", "Path=/")
            )
            previous = first.cookies[COOKIE_NAME]
            assert first.get("/api/v1/workspaces").json() == [
                {"id": str(first_space), "name": "First synthetic workspace", "role": "owner"}
            ]
            assert first.get(f"/api/v1/workspaces/{first_space}").status_code == 200
            unknown = first.get(f"/api/v1/workspaces/{uuid4()}")
            foreign = first.get(f"/api/v1/workspaces/{second_space}")
            assert unknown.status_code == foreign.status_code == 404
            assert unknown.json() == foreign.json()

            assert (
                second.post(
                    "/api/v1/session",
                    headers=origin,
                    json={"email": second_email, "password": PASSWORD},
                ).status_code
                == 204
            )
            assert second.get(f"/api/v1/workspaces/{first_space}").status_code == 404
            assert second.get(f"/api/v1/workspaces/{second_space}").json()["role"] == "viewer"

            assert first.post("/api/v1/session", headers=origin, json=login).status_code == 204
            replacement = first.cookies[COOKIE_NAME]
            assert replacement != previous
            with owner.connect() as connection:
                stored = connection.execute(
                    select(sessions.c.token_digest, sessions.c.revoked_at).where(
                        sessions.c.token_digest == token_digest(previous)
                    )
                ).one()
                assert stored.revoked_at is not None
            with TestClient(api, base_url=ORIGIN, cookies={COOKIE_NAME: previous}) as revoked:
                assert revoked.get("/api/v1/session").status_code == 401

            with owner.begin() as connection:
                connection.execute(delete(memberships).where(memberships.c.user_id == first_user))
            assert first.get("/api/v1/workspaces").json() == []
            assert first.get(f"/api/v1/workspaces/{first_space}").status_code == 404
            assert first.delete("/api/v1/session", headers=origin).status_code == 403
            assert (
                first.delete(
                    "/api/v1/session",
                    headers={
                        **origin,
                        "X-CSRF-Token": "invalid",
                    },
                ).status_code
                == 403
            )
            csrf = first.get("/api/v1/session").json()["csrf_token"]
            assert (
                first.delete(
                    "/api/v1/session",
                    headers={
                        **origin,
                        "X-CSRF-Token": csrf,
                    },
                ).status_code
                == 204
            )
            with TestClient(api, base_url=ORIGIN, cookies={COOKIE_NAME: replacement}) as revoked:
                assert revoked.get("/api/v1/session").status_code == 401

            with owner.begin() as connection:
                connection.execute(
                    update(sessions)
                    .where(sessions.c.user_id == second_user)
                    .values(
                        created_at=datetime.now(UTC) - timedelta(hours=2),
                        expires_at=datetime.now(UTC) - timedelta(hours=1),
                    )
                )
            assert second.get("/api/v1/session").status_code == 401

        with pytest.raises(ProgrammingError, match="permission denied"):
            with runtime.begin() as connection:
                connection.exec_driver_sql("CREATE TABLE permission_check (id integer)")
    finally:
        with owner.begin() as connection:
            user_ids = [first_user, second_user]
            connection.execute(delete(sessions).where(sessions.c.user_id.in_(user_ids)))
            connection.execute(delete(memberships).where(memberships.c.user_id.in_(user_ids)))
            connection.execute(
                delete(workspaces).where(workspaces.c.id.in_([first_space, second_space]))
            )
            connection.execute(delete(users).where(users.c.id.in_(user_ids)))
        runtime.dispose()
        owner.dispose()
