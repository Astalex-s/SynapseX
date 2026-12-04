import os
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, insert, select, update
from sqlalchemy.exc import ProgrammingError

from synapsex.api_contract import register_problem_handlers
from synapsex.identity.router import identity_router
from synapsex.identity.schema import memberships, sessions, users, workspaces
from synapsex.identity.service import IdentityService
from synapsex.modules.security.encryption import Keyring
from synapsex.modules.security.router import vault_router
from synapsex.modules.security.schema import ai_keys, audit_events, vault_entries
from synapsex.modules.security.vault import Vault

ORIGIN = "https://synapsex.test"
PASSWORD = "synthetic-vault-account-password"
VALUE = "synthetic-credential-for-vault-only"
AI_VALUE = "synthetic-ai-key-for-vault-only"


def test_secrets_are_scoped_reauthenticated_encrypted_and_audited(
    caplog: pytest.LogCaptureFixture,
) -> None:
    owner_url = os.getenv("SYNAPSEX_TEST_MIGRATION_DATABASE_URL")
    runtime_url = os.getenv("SYNAPSEX_TEST_DATABASE_URL")
    if not owner_url or not runtime_url:
        pytest.skip("Set both connection URLs for an isolated, migrated test PostgreSQL")
    owner = create_engine(owner_url, hide_parameters=True)
    runtime = create_engine(runtime_url, hide_parameters=True)
    actors = [uuid4(), uuid4()]
    scopes = [uuid4(), uuid4()]
    hashed = PasswordHasher().hash(PASSWORD)
    with owner.begin() as connection:
        for actor, scope in zip(actors, scopes, strict=True):
            connection.execute(
                insert(users).values(
                    id=actor,
                    email=f"{actor}@example.test",
                    password_hash=hashed,
                )
            )
            connection.execute(insert(workspaces).values(id=scope, name="Synthetic"))
            connection.execute(
                insert(memberships).values(
                    user_id=actor,
                    workspace_id=scope,
                    role="owner",
                )
            )
    identity = IdentityService(runtime, timedelta(hours=12))
    api = FastAPI()
    register_problem_handlers(api)
    api.include_router(identity_router(identity, ORIGIN))
    api.include_router(vault_router(identity, Vault(runtime, Keyring(2, {2: bytes(32)})), ORIGIN))
    root = f"/api/v1/workspaces/{scopes[0]}"
    other_root = f"/api/v1/workspaces/{scopes[1]}"
    try:
        with TestClient(api, base_url=ORIGIN) as left, TestClient(api, base_url=ORIGIN) as right:
            assert left.get(f"{root}/vault").status_code == 401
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
            headers = {
                "Origin": ORIGIN,
                "X-CSRF-Token": left.get("/api/v1/session").json()["csrf_token"],
            }
            right_headers = {
                "Origin": ORIGIN,
                "X-CSRF-Token": right.get("/api/v1/session").json()["csrf_token"],
            }
            assert right.get(f"{root}/vault").status_code == 404
            assert right.get(f"{root}/audit").status_code == 404
            assert (
                left.post(f"{root}/vault", json={"label": "Synthetic", "value": VALUE}).status_code
                == 403
            )
            created = left.post(
                f"{root}/vault", headers=headers, json={"label": "Synthetic", "value": VALUE}
            )
            assert created.status_code == 201 and VALUE not in created.text
            entry_id = created.json()["id"]
            reveal = f"{root}/vault/{entry_id}/reveal"
            assert left.get(f"{root}/vault").json()["items"] == [created.json()]
            assert (
                right.post(reveal, headers=right_headers, json={"password": PASSWORD}).status_code
                == 404
            )
            assert (
                right.post(
                    f"{other_root}/vault/{entry_id}/reveal",
                    headers=right_headers,
                    json={
                        "password": PASSWORD,
                    },
                ).status_code
                == 404
            )
            denied = left.post(reveal, headers=headers, json={"password": "wrong"})
            assert denied.status_code == 403 and denied.json()["code"] == "reauth_failed"
            opened = left.post(reveal, headers=headers, json={"password": PASSWORD})
            assert opened.json() == {"value": VALUE}
            assert opened.headers["Cache-Control"] == "no-store"
            ai = left.post(
                f"{root}/ai-keys", headers=headers, json={"label": "Provider", "value": AI_VALUE}
            )
            assert ai.status_code == 201 and AI_VALUE not in ai.text
            assert left.get(f"{root}/ai-keys").status_code == 405
            assert (
                left.post(
                    f"{root}/vault/{ai.json()['id']}/reveal",
                    headers=headers,
                    json={
                        "password": PASSWORD,
                    },
                ).status_code
                == 404
            )
            audited = left.get(f"{root}/audit")
            assert {(e["action"], e["result"]) for e in audited.json()["items"]} == {
                ("vault.create", "success"),
                ("vault.reveal", "success"),
                ("vault.reveal", "denied"),
                ("ai_key.create", "success"),
            }
            assert not any(
                value in audited.text + caplog.text for value in (VALUE, AI_VALUE, PASSWORD)
            )
            with owner.begin() as connection:
                row = connection.execute(
                    select(vault_entries).where(vault_entries.c.id == UUID(entry_id))
                ).one()
                assert row.key_version == 2 and len(row.nonce) == 12
                assert VALUE.encode() not in row.ciphertext
                assert (
                    connection.execute(
                        select(ai_keys.c.ciphertext).where(
                            ai_keys.c.workspace_id == scopes[0],
                        )
                    ).scalar_one()
                    != AI_VALUE.encode()
                )
                connection.execute(
                    update(memberships)
                    .where(
                        memberships.c.user_id == actors[0],
                    )
                    .values(role="viewer")
                )
            assert left.get(f"{root}/audit").status_code == 403
            assert (
                left.post(reveal, headers=headers, json={"password": PASSWORD}).status_code == 403
            )
        with pytest.raises(ProgrammingError, match="permission denied"):
            with runtime.begin() as connection:
                connection.execute(update(audit_events).values(result="error"))
        with pytest.raises(ProgrammingError, match="permission denied"):
            with runtime.connect() as connection:
                connection.execute(select(ai_keys.c.ciphertext))
    finally:
        with owner.begin() as connection:
            for table in (audit_events, ai_keys, vault_entries, memberships):
                connection.execute(delete(table).where(table.c.workspace_id.in_(scopes)))
            connection.execute(delete(sessions).where(sessions.c.user_id.in_(actors)))
            connection.execute(delete(workspaces).where(workspaces.c.id.in_(scopes)))
            connection.execute(delete(users).where(users.c.id.in_(actors)))
        runtime.dispose()
        owner.dispose()
