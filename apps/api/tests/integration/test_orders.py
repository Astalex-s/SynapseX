import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, insert

from synapsex.api_contract import register_problem_handlers
from synapsex.identity.router import identity_router
from synapsex.identity.schema import memberships, sessions, users, workspaces
from synapsex.identity.service import IdentityService
from synapsex.modules.crm.clients import ClientService
from synapsex.modules.crm.order_workbooks import XLSX_MIME, export_workbook, parse_workbook
from synapsex.modules.crm.orders import OrderInput, OrderService
from synapsex.modules.crm.router import client_router, order_router
from synapsex.modules.crm.schema import client_notes, clients, order_status_history, orders
from synapsex.modules.planning.tasks import TaskService
from synapsex.modules.projects.router import project_router
from synapsex.modules.projects.schema import projects
from synapsex.modules.projects.service import ProjectService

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
    api.include_router(client_router(identity, ClientService(runtime), ORIGIN))
    project_service = ProjectService(runtime, OrderService(runtime))
    api.include_router(project_router(identity, project_service, ORIGIN, TaskService(runtime)))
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
            assert_project_creation(
                left,
                right,
                project_service,
                left_space,
                right_space,
                left_id,
                right_id,
                order_id,
                auth,
                payload["title"],
            )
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

            download = left.get(f"{url}/export", params={"status": "in_progress"})
            assert download.status_code == 200 and download.headers["Content-Type"] == XLSX_MIME
            assert parse_workbook(download.content).records[0][1].title == payload["title"]
            template = left.get(f"{url}/export", params={"template": True})
            assert parse_workbook(template.content).records == []
            workbook = export_workbook(
                [OrderInput(title="Synthetic imported order", platform="Telegram")]
            )
            file_headers = {**auth, "Content-Type": XLSX_MIME}
            preview_url = f"{url}/import/preview"
            import_url = f"{url}/import"
            assert (
                right.post(
                    preview_url,
                    content=workbook,
                    headers={
                        "Origin": ORIGIN,
                        "Content-Type": XLSX_MIME,
                        "X-CSRF-Token": right.get("/api/v1/session").json()["csrf_token"],
                    },
                ).status_code
                == 404
            )
            assert left.post(preview_url, content=workbook, headers=auth).status_code == 415
            assert (
                left.post(preview_url, content=b"invalid", headers=file_headers).status_code == 422
            )
            preview = left.post(preview_url, content=workbook, headers=file_headers)
            assert preview.status_code == 200 and preview.json()["valid_count"] == 1
            assert len(left.get(url).json()["items"]) == 1
            assert (
                left.post(
                    import_url,
                    params={"fingerprint": "0" * 64},
                    content=workbook,
                    headers=file_headers,
                ).status_code
                == 409
            )
            fingerprint = {"fingerprint": preview.json()["fingerprint"]}
            assert left.post(
                import_url, params=fingerprint, content=workbook, headers=file_headers
            ).json() == {
                "created": 1,
                "skipped": 0,
            }
            assert left.post(
                import_url, params=fingerprint, content=workbook, headers=file_headers
            ).json() == {
                "created": 0,
                "skipped": 1,
            }
            assert len(left.get(url).json()["items"]) == 2
            two_rows = export_workbook(
                [
                    OrderInput(title="Must not be partially imported", platform="Kwork"),
                    OrderInput(title="Second row", platform="Kwork"),
                ]
            )
            preview_two = parse_workbook(two_rows)
            first_key, second_key = [record[0] for record in preview_two.records]
            assert (
                left.post(
                    url,
                    json=payload,
                    headers={
                        **auth,
                        "Idempotency-Key": str(second_key),
                    },
                ).status_code
                == 201
            )
            collision = left.post(
                import_url,
                params={"fingerprint": preview_two.preview.fingerprint},
                content=two_rows,
                headers=file_headers,
            )
            assert collision.status_code == 409
            assert left.get(f"{url}/{first_key}").status_code == 404

            contacts_url = f"/api/v1/workspaces/{left_space}/clients"
            other_contacts = f"/api/v1/workspaces/{right_space}/clients"
            client_key = str(uuid4())
            contact_headers = {**auth, "Idempotency-Key": client_key}
            lead = {
                "name": "Synthetic contact",
                "kind": "lead",
                "status": "new",
                "company": "Synthetic studio",
                "niche": "Design",
                "source": "Kwork",
                "contacts": "fixture@example.test",
                "message_template": "Synthetic draft",
            }
            assert left.post(contacts_url, json=lead, headers=contact_headers).status_code == 201
            assert (
                left.post(contacts_url, json=lead, headers=contact_headers).headers["ETag"] == '"1"'
            )
            assert [
                item["id"]
                for item in left.get(contacts_url, params={"kind": "lead"}).json()["items"]
            ] == [client_key]
            contact_url = f"{contacts_url}/{client_key}"
            notes_url = f"{contact_url}/notes"
            assert right.get(f"{other_contacts}/{client_key}/notes").status_code == 404
            note_headers = {**auth, "Idempotency-Key": str(uuid4())}
            recorded = left.post(
                notes_url, json={"body": "Synthetic meeting"}, headers=note_headers
            )
            assert recorded.status_code == 201
            assert (
                left.post(
                    notes_url, json={"body": "Synthetic meeting"}, headers=note_headers
                ).json()
                == recorded.json()
            )
            assert (
                left.post(notes_url, json={"body": "Different"}, headers=note_headers).status_code
                == 409
            )
            assert (
                left.patch(
                    contact_url,
                    json={**lead, "kind": "client", "status": "active"},
                    headers={**auth, "If-Match": '"1"'},
                ).status_code
                == 200
            )
            assert (
                left.patch(contact_url, json=lead, headers={**auth, "If-Match": '"1"'}).status_code
                == 409
            )
            assert left.get(contacts_url, params={"kind": "lead"}).json()["items"] == []
            assert (
                left.get(contacts_url, params={"kind": "client", "search": "studio"}).json()[
                    "items"
                ][0]["id"]
                == client_key
            )
            assert left.get(notes_url).json()["items"] == [recorded.json()]
            conversion_url = f"/api/v1/workspaces/{left_space}/projects/from-order/{order_id}"
            before_archive = left.post(conversion_url, headers=auth).json()
            archived = left.patch(
                order_url,
                json={**payload, "title": "Archived source", "status": "archived"},
                headers={**auth, "If-Match": '"2"'},
            )
            assert archived.status_code == 200
            assert left.post(conversion_url, headers=auth).json() == before_archive
            project_url = f"/api/v1/workspaces/{left_space}/projects/{before_archive['id']}"
            project_archive = left.patch(
                f"{project_url}/archive",
                json={"archived": True},
                headers={**auth, "If-Match": '"1"'},
            )
            assert project_archive.status_code == 200
            assert left.post(conversion_url, headers=auth).json() == project_archive.json()
            assert {
                transition["status"]
                for transition in left.get(f"{order_url}/history").json()["items"]
            } == {"new", "in_progress", "archived"}
    finally:
        with owner.begin() as connection:
            connection.execute(delete(projects).where(projects.c.workspace_id.in_(spaces)))
            connection.execute(delete(client_notes).where(client_notes.c.workspace_id.in_(spaces)))
            connection.execute(delete(clients).where(clients.c.workspace_id.in_(spaces)))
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


def assert_project_creation(
    left: TestClient,
    right: TestClient,
    service: ProjectService,
    left_space: UUID,
    right_space: UUID,
    left_id: UUID,
    right_id: UUID,
    order_id: UUID,
    auth: dict[str, str],
    order_title: str,
) -> None:
    url = f"/api/v1/workspaces/{left_space}/projects"
    other_url = f"/api/v1/workspaces/{right_space}/projects"
    key = {**auth, "Idempotency-Key": str(uuid4())}
    payload = {"name": "  Personal project  ", "description": "First draft"}
    assert (
        left.post(url, json=payload, headers={"Idempotency-Key": str(uuid4())}).status_code == 403
    )
    response = left.post(url, json=payload, headers=key)
    assert response.status_code == 201
    personal = response.json()
    assert personal["order_id"] is None and personal["name"] == "Personal project"
    assert left.post(url, json=payload, headers=key).json() == personal
    assert left.post(url, json={**payload, "name": "Different"}, headers=key).status_code == 409
    assert left.post(url, json={**payload, "name": "bad\x00"}, headers=key).status_code == 422

    endpoint = f"{url}/from-order/{order_id}"
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(service.from_order, left_space, left_id, order_id) for _ in range(2)]
        first, second = [job.result(timeout=10) for job in jobs]
    assert first == second and first.name == order_title and first.order_id == order_id
    assert left.post(endpoint, headers=auth).json() == first.model_dump(mode="json")
    assert left.post(f"{url}/from-order/{uuid4()}", headers=auth).status_code == 404
    assert right.get(f"{other_url}/{first.id}").status_code == 404
    assert right.get(f"{url}/{first.id}").status_code == 404
    assert service.list(left_space, right_id, None, 25).items == []
    auth_right = {
        "Origin": ORIGIN,
        "X-CSRF-Token": right.get("/api/v1/session").json()["csrf_token"],
    }
    assert right.post(f"{other_url}/from-order/{order_id}", headers=auth_right).status_code == 404
    assert left.get(f"{url}/{first.id}").json() == first.model_dump(mode="json")
    page = left.get(url, params={"limit": 1}).json()
    assert [item["id"] for item in page["items"]] == [str(first.id)]
    page = left.get(url, params={"after": page["next_cursor"]}).json()
    assert [item["id"] for item in page["items"]] == [personal["id"]]
