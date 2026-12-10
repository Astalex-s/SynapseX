import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from argon2 import PasswordHasher
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, insert, update
from sqlalchemy.exc import IntegrityError

from synapsex.api_contract import register_problem_handlers
from synapsex.identity.router import identity_router
from synapsex.identity.schema import memberships, sessions, users, workspaces
from synapsex.identity.service import IdentityService
from synapsex.modules.ai.accounting import BudgetedGateway
from synapsex.modules.ai.conversation_router import conversation_router
from synapsex.modules.ai.conversations import Conversations, conversations, messages
from synapsex.modules.ai.gateway import Gateway, Model, ModelPrice, ProviderResult, Usage
from synapsex.modules.ai.ledger import PostgresBudgetLedger, budgets, reservations
from synapsex.modules.ai.router import generation_router
from synapsex.modules.crm.orders import OrderInput, OrderService
from synapsex.modules.crm.schema import order_status_history, orders
from synapsex.modules.files.links import links
from synapsex.modules.files.quarantine import Quarantine, files
from synapsex.modules.files.router import files_router
from synapsex.modules.files.scanner import ScanUnavailable, ScanVerdict
from synapsex.modules.knowledge.article_router import article_router
from synapsex.modules.knowledge.articles import Articles, versions
from synapsex.modules.knowledge.articles import items as knowledge_items
from synapsex.modules.knowledge.notes import Notes, notes
from synapsex.modules.knowledge.router import note_router
from synapsex.modules.knowledge.search import search_router
from synapsex.modules.planning.router import task_router
from synapsex.modules.planning.schema import tasks
from synapsex.modules.planning.tasks import TaskService
from synapsex.modules.projects.portfolio import Portfolio
from synapsex.modules.projects.router import project_router
from synapsex.modules.projects.schema import (
    portfolio_drafts,
    portfolio_publications,
    project_milestones,
    projects,
)
from synapsex.modules.projects.service import ProjectService

ORIGIN = "https://synapsex.test"
PASSWORD = "synthetic-project-task-password"


def test_project_links_preserve_task_visibility_and_bound_the_overview(tmp_path: Path) -> None:
    owner_url = os.getenv("SYNAPSEX_TEST_MIGRATION_DATABASE_URL")
    runtime_url = os.getenv("SYNAPSEX_TEST_DATABASE_URL")
    if not owner_url or not runtime_url:
        pytest.skip("Set connection URLs for an isolated, migrated test PostgreSQL")
    owner = create_engine(owner_url, hide_parameters=True)
    runtime = create_engine(runtime_url, hide_parameters=True)
    author, peer, scope, other_scope = (uuid4() for _ in range(4))
    scopes, actors = [scope, other_scope], [author, peer]
    hashed = PasswordHasher().hash(PASSWORD)
    today = datetime(2092, 1, 1, tzinfo=UTC)
    task_ids = [uuid4() for _ in range(10)]
    with owner.begin() as conn:
        conn.execute(
            insert(users),
            [
                {"id": actor, "email": f"{actor}@example.test", "password_hash": hashed}
                for actor in actors
            ],
        )
        conn.execute(insert(workspaces), [{"id": item, "name": "Synthetic"} for item in scopes])
        conn.execute(
            insert(memberships),
            [
                {"workspace_id": space, "user_id": actor, "role": "member"}
                for space, actor in [(scope, author), (scope, peer), (other_scope, peer)]
            ],
        )
        conn.execute(
            insert(tasks),
            [
                {
                    "id": task_id,
                    "workspace_id": scope,
                    "title": f"Task {index}",
                    "description": "",
                    "status": "completed" if index == 6 else "open",
                    "start_date": (today + timedelta(days=index)).date() if index < 8 else None,
                    "due_date": (today - timedelta(days=1)).date() if index in (0, 9) else None,
                    "archived_at": today if index == 7 else None,
                    "version": 1,
                    "created_at": today,
                    "updated_at": today,
                }
                for index, task_id in enumerate(task_ids)
            ],
        )
    api = FastAPI()
    register_problem_handlers(api)
    identity = IdentityService(runtime, timedelta(hours=12))
    planning = TaskService(runtime)
    order_service = OrderService(runtime)
    project_service = ProjectService(runtime, order_service)
    api.include_router(identity_router(identity, ORIGIN))
    price = ModelPrice("fixture-v1", "USD", Decimal("1"), Decimal("2"))
    model = Model("synthetic", "fixture", "fixture-1", "test", 512, 64, price)
    provider = SyntheticGeneration()
    gateway = BudgetedGateway(
        Gateway({model.id: model}, {"fixture": provider}), PostgresBudgetLedger(runtime)
    )
    api.include_router(generation_router(identity, gateway, ORIGIN))
    api.include_router(conversation_router(identity, Conversations(runtime), ORIGIN))
    with owner.begin() as conn:
        conn.execute(insert(budgets).values(workspace_id=scope, currency="USD", amount=1))
    api.include_router(note_router(identity, Notes(runtime), ORIGIN))
    api.include_router(article_router(identity, Articles(runtime), ORIGIN))
    api.include_router(search_router(identity, runtime, ORIGIN))
    api.include_router(
        files_router(
            identity,
            Quarantine(runtime, tmp_path, scan_fixture, retention=timedelta(days=7)),
            ORIGIN,
        )
    )
    api.include_router(task_router(identity, planning, ORIGIN))
    api.include_router(project_router(identity, project_service, ORIGIN, planning))
    root = f"/api/v1/workspaces/{scope}"
    task = f"{root}/tasks/{task_ids[0]}"
    payload = {"title": "Task 0", "description": "", "priority": "normal", "estimate_seconds": None}

    try:
        with TestClient(api, base_url=ORIGIN) as left, TestClient(api, base_url=ORIGIN) as right:
            left_auth, right_auth = [
                sign_in(client, actor) for client, actor in zip((left, right), actors, strict=True)
            ]
            assert_personal_conversation(
                left, right, f"{root}/ai/conversations", left_auth, right_auth
            )
            order = order_service.create(
                scope, author, uuid4(), OrderInput(title="Synthetic order", platform="Test")
            )
            chat_url = f"{root}/ai/conversations"
            order_context = {"order_id": str(order.id)}
            order_headers = {**left_auth, "Idempotency-Key": str(uuid4())}
            order_payload = {"title": "Order conversation", **order_context}
            order_chat = left.post(chat_url, json=order_payload, headers=order_headers)
            assert order_chat.status_code == 201
            assert left.post(chat_url, json=order_payload, headers=order_headers).json() == (
                order_chat.json()
            )
            assert left.get(chat_url, params=order_context).json()["items"] == [order_chat.json()]
            assert order_chat.json() not in left.get(chat_url).json()["items"]
            assert right.get(chat_url, params=order_context).json()["items"] == []
            assert (
                right.get(
                    f"/api/v1/workspaces/{other_scope}/ai/conversations", params=order_context
                ).status_code
                == 404
            )
            assert (
                left.post(
                    chat_url, json={"title": "Order conversation"}, headers=order_headers
                ).status_code
                == 409
            )
            ai_url = f"{root}/ai/generate"
            run_key = str(uuid4())
            request = {"model": "synthetic", "prompt": "Synthetic prompt", "max_output_tokens": 16}
            ai_headers = {**left_auth, "Idempotency-Key": run_key}
            assert (
                left.post(ai_url, json=request, headers={"Idempotency-Key": run_key}).status_code
                == 403
            )
            assert (
                right.post(
                    f"/api/v1/workspaces/{other_scope}/ai/generate",
                    json=request,
                    headers={**right_auth, "Idempotency-Key": run_key},
                ).status_code
                == 409
            )
            generated = left.post(ai_url, json=request, headers=ai_headers)
            assert generated.status_code == 200 and generated.headers["Cache-Control"] == "no-store"
            result = generated.json()
            assert result["run_id"] == run_key and result["model"] == "synthetic"
            assert result["price_version"] == "fixture-v1" and Decimal(result["cost"]) == Decimal(
                "0.000007"
            )
            assert left.post(ai_url, json=request, headers=ai_headers).status_code == 409
            assert provider.calls == 1
            assert_articles(
                left,
                right,
                f"{root}/knowledge",
                f"/api/v1/workspaces/{other_scope}/knowledge",
                left_auth,
            )
            assert_notes(
                left, right, f"{root}/notes", f"/api/v1/workspaces/{other_scope}/notes", left_auth
            )
            search_url = f"{root}/search"
            files_url = f"{root}/files"
            upload_headers = {
                **left_auth,
                "Content-Type": "application/octet-stream",
                "Idempotency-Key": str(uuid4()),
                "X-File-Name": "plan.txt",
            }
            valid = left.post(files_url, content=b"plan", headers=upload_headers)
            assert valid.status_code == 201 and valid.json()["size"] == 4
            assert (
                left.post(files_url, content=b"plan", headers=upload_headers).json() == valid.json()
            )
            assert (
                left.post(
                    files_url,
                    content=b"plan",
                    headers={**upload_headers, "X-File-Name": "../plan.txt"},
                ).status_code
                == 422
            )
            assert left.get(files_url).json()["items"] == [valid.json()]
            assert right.get(f"/api/v1/workspaces/{other_scope}/files").json()["items"] == []
            assert len(list(tmp_path.glob("*/*"))) == 1
            file_url = f"{files_url}/{valid.json()['id']}"
            assert left.get(f"{file_url}/content").status_code == 409
            assert left.post(f"{file_url}/scan", headers=left_auth).json()["state"] == "clean"
            download = left.get(f"{file_url}/content")
            assert (
                download.content == b"plan"
                and download.headers["X-Content-Type-Options"] == "nosniff"
            )
            assert (
                right.get(
                    f"/api/v1/workspaces/{other_scope}/files/{valid.json()['id']}/content"
                ).status_code
                == 404
            )
            for content, status in ((b"blocked", 200), (b"scanner unavailable", 503)):
                new_file = left.post(
                    files_url,
                    content=content,
                    headers={
                        **upload_headers,
                        "Idempotency-Key": str(uuid4()),
                    },
                ).json()
                path = f"{files_url}/{new_file['id']}"
                result = left.post(f"{path}/scan", headers=left_auth)
                assert result.status_code == status
                if status == 200:
                    assert result.json()["state"] == "rejected"
                assert left.get(f"{path}/content").status_code == 409
            found = left.get(search_url, params={"query": "draft", "limit": 1})
            assert found.status_code == 200 and found.headers["Cache-Control"] == "no-store"
            first = found.json()
            cursor = first["next_cursor"]
            second = left.get(
                search_url,
                params={
                    "query": "draft",
                    "limit": 1,
                    "after_id": cursor["id"],
                    "after_kind": cursor["kind"],
                },
            ).json()
            assert first["items"][0]["id"] != second["items"][0]["id"]
            assert (
                right.get(
                    f"/api/v1/workspaces/{other_scope}/search", params={"query": "draft"}
                ).json()["items"]
                == []
            )
            assert (
                left.get(search_url, params={"query": "согласования"}).json()["items"][0]["kind"]
                == "article"
            )
            project = new_project(left, f"{root}/projects", left_auth)
            peer_project = new_project(right, f"{root}/projects", right_auth)
            outside = new_project(right, f"/api/v1/workspaces/{other_scope}/projects", right_auth)
            assert_milestones(
                left,
                right,
                f"{root}/projects/{project}/milestones",
                f"{root}/projects/{peer_project}/milestones",
                left_auth,
                right_auth,
            )
            assert left.get(f"{task}/project").json() is None
            for denied in (outside, peer_project):
                result = left.patch(
                    f"{task}/details",
                    json={**payload, "project_id": denied},
                    headers={**left_auth, "If-Match": '"1"'},
                )
                assert result.status_code == 404
            with pytest.raises(IntegrityError, match="fk_task_project"), owner.begin() as conn:
                conn.execute(
                    update(tasks).where(tasks.c.id == task_ids[0]).values(project_id=outside)
                )
            result = left.patch(
                f"{task}/details",
                json={**payload, "project_id": project},
                headers={**left_auth, "If-Match": '"1"'},
            )
            assert result.status_code == 200 and result.headers["ETag"] == '"2"'
            assert left.get(f"{task}/project").json() == {
                "id": project,
                "name": "Synthetic project",
            }
            assert right.get(task).status_code == 200 and "project_id" not in right.get(task).json()
            assert right.get(f"{task}/project").json() is None
            for new_link in (peer_project, None):
                assert (
                    right.patch(
                        f"{task}/details",
                        json={**payload, "project_id": new_link},
                        headers={**right_auth, "If-Match": '"2"'},
                    ).status_code
                    == 404
                )
            # An existing client can edit workspace fields without changing the private link.
            assert (
                right.patch(
                    f"{task}/details", json=payload, headers={**right_auth, "If-Match": '"2"'}
                ).status_code
                == 200
            )
            assert (
                left.patch(
                    f"{task}/details",
                    json={**payload, "project_id": None},
                    headers={**left_auth, "If-Match": '"2"'},
                ).status_code
                == 409
            )
            with owner.begin() as conn:
                conn.execute(
                    update(tasks).where(tasks.c.id.in_(task_ids[1:])).values(project_id=project)
                )
            overview = f"{root}/projects/{project}/upcoming-tasks?day={today.date()}"
            items = left.get(overview).json()
            assert [item["id"] for item in items] == [str(task_id) for task_id in task_ids[:5]]
            assert all(set(item) == {"id", "title", "day"} for item in items)
            later = left.get(f"{root}/projects/{project}/upcoming-tasks?day=2092-01-06").json()
            assert [item["id"] for item in later] == [str(task_ids[5])]
            assert right.get(overview).status_code == 404
            project_url = f"{root}/projects/{project}"
            note_id = left.get(f"{root}/notes?status=archived").json()["items"][0]["id"]
            project_files = f"{files_url}/links/project/{project}"
            note_files = f"{files_url}/links/note/{note_id}"
            scanned_id = valid.json()["id"]
            for url in (note_files, project_files, project_files):
                assert (
                    left.put(
                        f"{url}/{scanned_id}", json={"linked": True}, headers=left_auth
                    ).status_code
                    == 200
                )
            assert left.get(note_files).json()["items"][0]["id"] == scanned_id
            assert right.get(project_files).status_code == 404
            assert right.get(note_files).json()["items"] == []
            lifecycle = f"{file_url}/lifecycle"
            assert (
                left.put(lifecycle, json={"action": "trash"}, headers=left_auth).status_code == 409
            )
            assert right.get(f"{file_url}/content").status_code == 404
            assert (
                right.put(
                    f"{note_files}/{scanned_id}", json={"linked": False}, headers=right_auth
                ).status_code
                == 404
            )
            archive_url = f"{project_url}/archive"
            version_one = {"If-Match": '"1"'}
            before = left.get(f"{project_url}/milestones").json()
            assert (
                right.patch(
                    archive_url, json={"archived": True}, headers={**right_auth, **version_one}
                ).status_code
                == 404
            )
            archived = left.patch(
                archive_url, json={"archived": True}, headers={**left_auth, **version_one}
            )
            assert archived.status_code == 200 and archived.json()["archived_at"]
            assert left.get(f"{root}/projects").json()["items"] == []
            assert left.get(f"{root}/projects?archived=true").json()["items"][0]["id"] == project
            assert (
                left.patch(
                    archive_url, json={"archived": False}, headers={**left_auth, **version_one}
                ).status_code
                == 409
            )
            restored = left.patch(
                archive_url, json={"archived": False}, headers={**left_auth, "If-Match": '"2"'}
            )
            assert restored.status_code == 200 and restored.json()["archived_at"] is None
            assert left.get(f"{project_url}/milestones").json() == before
            assert left.get(overview).json() == items
            access_url = f"{project_url}/access"
            context = {"project_id": str(project)}
            project_chat_headers = {**right_auth, "Idempotency-Key": str(uuid4())}
            project_chat_payload = {"title": "Project conversation", **context}
            assert left.get(chat_url, params={**context, **order_context}).status_code == 422
            assert (
                left.post(
                    chat_url, json={**project_chat_payload, **order_context}, headers=order_headers
                ).status_code
                == 422
            )
            assert right.get(chat_url, params=context).status_code == 404
            assert (
                right.post(
                    chat_url, json=project_chat_payload, headers=project_chat_headers
                ).status_code
                == 404
            )
            change_access = {"email": f"{peer}@example.test", "password": PASSWORD, "grant": True}
            assert (
                left.put(
                    access_url, json={**change_access, "password": "wrong"}, headers=left_auth
                ).status_code
                == 403
            )
            for _ in range(2):
                assert (
                    left.put(access_url, json=change_access, headers=left_auth).status_code == 200
                )
            assert right.get(project_url).json()["project_owner"] is False
            project_chat = right.post(
                chat_url, json=project_chat_payload, headers=project_chat_headers
            )
            assert project_chat.status_code == 201
            project_messages = f"{chat_url}/{project_chat.json()['id']}/messages"
            assert right.get(chat_url, params={**context, "limit": 1}).json()["items"] == [
                project_chat.json()
            ]
            assert left.get(project_messages).status_code == 404
            message = {"body": "Project notes"}
            assert (
                right.post(project_messages, json=message, headers=project_chat_headers).status_code
                == 201
            )
            assert right.get(project_messages).json()["items"][0]["body"] == message["body"]
            draft_url = f"{project_url}/portfolio-draft"
            completion_url = f"{project_url}/completion"
            assert left.post(draft_url, headers=left_auth).status_code == 409
            assert right.post(draft_url, headers=right_auth).status_code == 404
            complete = left.patch(
                completion_url, json={"completed": True}, headers={**left_auth, "If-Match": '"3"'}
            )
            assert complete.status_code == 200 and complete.json()["completed_at"]
            assert (
                left.patch(
                    completion_url,
                    json={"completed": False},
                    headers={**left_auth, "If-Match": '"3"'},
                ).status_code
                == 409
            )
            draft = left.post(draft_url, headers=left_auth)
            assert draft.status_code == 200 and draft.json()["body"] == ""
            assert left.post(draft_url, headers=left_auth).json() == draft.json()
            publish_url = f"{project_url}/portfolio-publication"
            first_version = {**left_auth, "If-Match": '"1"'}
            assert (
                left.post(publish_url, json={"reviewed": True}, headers=first_version).status_code
                == 409
            )
            case_content = {"title": "Public title", "body": "Public body"}
            assert left.patch(draft_url, json=case_content, headers=first_version).json() == 2
            assert (
                left.post(publish_url, json={"reviewed": False}, headers=first_version).status_code
                == 422
            )
            assert (
                left.post(publish_url, json={"reviewed": True}, headers=first_version).status_code
                == 409
            )
            second_version = {**left_auth, "If-Match": '"2"'}
            published = left.post(publish_url, json={"reviewed": True}, headers=second_version)
            assert published.status_code == 200
            case_id = UUID(published.json()["id"])
            assert Portfolio(runtime).get_public(case_id).model_dump() == case_content
            assert (
                left.patch(
                    draft_url, json={**case_content, "body": "Private edit"}, headers=second_version
                ).json()
                == 3
            )
            assert Portfolio(runtime).get_public(case_id).model_dump() == case_content
            assert right.put(publish_url, headers=right_auth).status_code == 404
            assert left.put(publish_url, headers=left_auth).status_code == 200
            assert left.post(draft_url, headers=left_auth).json()["publication_id"] is None
            assert right.get(project_files).json()["items"][0]["id"] == scanned_id
            assert right.get(f"{file_url}/content").content == b"plan"
            assert (
                right.put(
                    f"{project_files}/{scanned_id}", json={"linked": False}, headers=right_auth
                ).status_code
                == 404
            )
            assert right.get(overview).json() == items
            assert right.get(f"{project_url}/milestones").json() == before
            assert (
                right.patch(
                    archive_url, json={"archived": True}, headers={**right_auth, "If-Match": '"3"'}
                ).status_code
                == 404
            )
            assert right.put(access_url, json=change_access, headers=right_auth).status_code == 404
            assert (
                left.put(
                    access_url, json={**change_access, "grant": False}, headers=left_auth
                ).status_code
                == 200
            )
            assert right.get(project_url).status_code == 404
            assert right.get(chat_url, params=context).status_code == 404
            assert right.get(project_messages).status_code == 404
            assert (
                right.post(project_messages, json=message, headers=project_chat_headers).status_code
                == 404
            )
            assert (
                right.post(
                    chat_url, json=project_chat_payload, headers=project_chat_headers
                ).status_code
                == 404
            )
            assert (
                left.put(
                    f"{project_files}/{scanned_id}", json={"linked": False}, headers=left_auth
                ).status_code
                == 200
            )
            assert right.get(f"{file_url}/content").content == b"plan"
            assert (
                left.patch(
                    f"{task}/details",
                    json={**payload, "project_id": None},
                    headers={**left_auth, "If-Match": '"3"'},
                ).status_code
                == 200
            )
            assert left.get(f"{task}/project").json() is None
            assert (
                left.put(
                    f"{note_files}/{scanned_id}", json={"linked": False}, headers=left_auth
                ).status_code
                == 200
            )
            assert left.put(lifecycle, json={"action": "trash"}, headers=left_auth).json()[
                "trashed_at"
            ]
            assert left.get(f"{file_url}/content").status_code == 404
            assert left.get(f"{files_url}?trash=true").json()["items"][0]["id"] == scanned_id
            assert (
                left.put(
                    f"{note_files}/{scanned_id}", json={"linked": True}, headers=left_auth
                ).status_code
                == 404
            )
            assert (
                left.put(lifecycle, json={"action": "purge"}, headers=left_auth).status_code == 409
            )
            assert (
                left.put(lifecycle, json={"action": "restore"}, headers=left_auth).json()[
                    "trashed_at"
                ]
                is None
            )
            assert left.get(f"{file_url}/content").content == b"plan"
            assert (
                left.put(lifecycle, json={"action": "trash"}, headers=left_auth).status_code == 200
            )
            with owner.begin() as conn:
                conn.execute(
                    update(files)
                    .where(files.c.id == UUID(scanned_id))
                    .values(trashed_at=datetime.now(UTC) - timedelta(days=8))
                )
            assert (
                left.put(lifecycle, json={"action": "purge"}, headers=left_auth).status_code == 200
            )
            assert left.get(f"{files_url}?trash=true").json()["items"] == []
            assert not any(path.read_bytes() == b"plan" for path in tmp_path.glob("*/*"))
            assert [item["id"] for item in left.get(overview).json()] == [
                str(task_id) for task_id in task_ids[1:6]
            ]
    finally:
        with owner.begin() as conn:
            conn.execute(delete(messages).where(messages.c.workspace_id.in_(scopes)))
            conn.execute(delete(conversations).where(conversations.c.workspace_id.in_(scopes)))
            conn.execute(delete(reservations).where(reservations.c.workspace_id.in_(scopes)))
            conn.execute(delete(budgets).where(budgets.c.workspace_id.in_(scopes)))
            for table in links.values():
                conn.execute(delete(table).where(table.c.workspace_id.in_(scopes)))
            conn.execute(delete(files).where(files.c.workspace_id.in_(scopes)))
            conn.execute(delete(versions).where(versions.c.workspace_id.in_(scopes)))
            conn.execute(delete(knowledge_items).where(knowledge_items.c.workspace_id.in_(scopes)))
            conn.execute(delete(notes).where(notes.c.workspace_id.in_(scopes)))
            conn.execute(delete(tasks).where(tasks.c.workspace_id.in_(scopes)))
            conn.execute(
                delete(project_milestones).where(project_milestones.c.workspace_id.in_(scopes))
            )
            conn.execute(
                delete(portfolio_publications).where(
                    portfolio_publications.c.workspace_id.in_(scopes)
                )
            )
            conn.execute(
                delete(portfolio_drafts).where(portfolio_drafts.c.workspace_id.in_(scopes))
            )
            conn.execute(delete(projects).where(projects.c.workspace_id.in_(scopes)))
            conn.execute(
                delete(order_status_history).where(order_status_history.c.workspace_id.in_(scopes))
            )
            conn.execute(delete(orders).where(orders.c.workspace_id.in_(scopes)))
            conn.execute(delete(sessions).where(sessions.c.user_id.in_(actors)))
            conn.execute(delete(memberships).where(memberships.c.user_id.in_(actors)))
            conn.execute(delete(workspaces).where(workspaces.c.id.in_(scopes)))
            conn.execute(delete(users).where(users.c.id.in_(actors)))
        runtime.dispose()
        owner.dispose()


def assert_personal_conversation(
    left: TestClient, right: TestClient, url: str, auth: dict[str, str], other_auth: dict[str, str]
) -> None:
    headers = {**auth, "Idempotency-Key": str(uuid4())}
    payload = {"title": "Synthetic conversation"}
    created = left.post(url, json=payload, headers=headers)
    assert created.status_code == 201 and created.headers["Cache-Control"] == "no-store"
    assert left.post(url, json=payload, headers=headers).json() == created.json()
    endpoint = f"{url}/{created.json()['id']}/messages"
    assert right.get(url).json()["items"] == []
    assert right.get(endpoint).status_code == 404
    assert (
        right.post(
            endpoint,
            json={"body": "Forbidden"},
            headers={
                **other_auth,
                "Idempotency-Key": str(uuid4()),
            },
        ).status_code
        == 404
    )
    first = left.post(endpoint, json={"body": "Original text\nSecond line"}, headers=headers)
    assert first.status_code == 201
    assert (
        left.post(endpoint, json={"body": first.json()["body"]}, headers=headers).json()
        == first.json()
    )
    assert left.post(endpoint, json={"body": "Different"}, headers=headers).status_code == 409
    second = left.post(
        endpoint, json={"body": "Next"}, headers={**auth, "Idempotency-Key": str(uuid4())}
    )
    page = left.get(endpoint, params={"limit": 1}).json()
    assert page["items"] == [second.json()]
    assert left.get(endpoint, params={"before": page["next_cursor"]}).json()["items"] == [
        first.json()
    ]


class SyntheticGeneration:
    def __init__(self) -> None:
        self.calls = 0

    async def generate(self, model: str, prompt: str, max_output_tokens: int) -> ProviderResult:
        self.calls += 1
        assert (model, prompt, max_output_tokens) == ("fixture-1", "Synthetic prompt", 16)
        return ProviderResult("Synthetic result", Usage(3, 2))


def scan_fixture(data: bytes) -> ScanVerdict:
    if data == b"scanner unavailable":
        raise ScanUnavailable
    return "rejected" if data == b"blocked" else "clean"


def assert_articles(
    left: TestClient, right: TestClient, url: str, other: str, auth: dict[str, str]
) -> None:
    headers = {**auth, "Idempotency-Key": str(uuid4())}
    payload = {
        "title": "Первый черновик",
        "body": "Этап согласования",
        "category": "custom",
        "tags": [" План ", "план"],
    }
    created = left.post(url, json=payload, headers=headers)
    assert created.status_code == 201
    article = created.json()
    assert article["tags"] == ["план"]
    assert left.post(url, json=payload, headers=headers).json() == article
    path = f"{url}/{article['id']}"
    assert left.get(path).json() == article
    assert (
        left.get(url, params={"query": "согласования план"}).json()["items"][0]["id"]
        == article["id"]
    )
    assert right.get(other, params={"query": "согласования"}).json()["items"] == []
    assert right.get(f"{other}/{article['id']}/versions").status_code == 404
    changed = left.patch(
        path, json={**payload, "title": "Итог"}, headers={**auth, "If-Match": '"1"'}
    )
    assert changed.status_code == 200 and changed.headers["ETag"] == '"2"'
    assert left.patch(path, json=payload, headers={**auth, "If-Match": '"1"'}).status_code == 409
    assert left.get(url, params={"query": "черновик"}).json()["items"] == []
    assert left.get(f"{path}/versions", params={"after": 2}).json()["items"] == [article]


def assert_notes(
    left: TestClient, right: TestClient, url: str, other_url: str, auth: dict[str, str]
) -> None:
    headers = {**auth, "Idempotency-Key": str(uuid4())}
    payload = {"title": "Synthetic", "body": "**Draft** <script>literal</script>", "pinned": True}
    created = left.post(url, json=payload, headers=headers)
    assert created.status_code == 201 and created.headers["ETag"] == '"1"'
    saved = created.json()
    assert saved["body"] == payload["body"]
    assert left.post(url, json=payload, headers=headers).json() == saved
    unpinned = left.post(
        url,
        json={**payload, "title": "Other", "pinned": False},
        headers={**auth, "Idempotency-Key": str(uuid4())},
    ).json()
    page = left.get(url, params={"limit": 1}).json()
    assert page["items"][0]["id"] == saved["id"]
    assert (
        left.get(url, params={"after": page["next_cursor"]}).json()["items"][0]["id"]
        == unpinned["id"]
    )
    endpoint = f"{url}/{saved['id']}"
    assert right.get(f"{other_url}/{saved['id']}").status_code == 404
    changed = left.patch(
        endpoint, json={**payload, "status": "archived"}, headers={**auth, "If-Match": '"1"'}
    )
    assert changed.status_code == 200 and changed.headers["ETag"] == '"2"'
    assert (
        left.patch(endpoint, json=payload, headers={**auth, "If-Match": '"1"'}).status_code == 409
    )
    assert left.get(url, params={"status": "archived"}).json()["items"][0]["id"] == saved["id"]


def sign_in(client: TestClient, actor: UUID) -> dict[str, str]:
    assert (
        client.post(
            "/api/v1/session",
            headers={"Origin": ORIGIN},
            json={"email": f"{actor}@example.test", "password": PASSWORD},
        ).status_code
        == 204
    )
    csrf: str = client.get("/api/v1/session").json()["csrf_token"]
    return {"Origin": ORIGIN, "X-CSRF-Token": csrf}


def new_project(client: TestClient, url: str, auth: dict[str, str]) -> str:
    response = client.post(
        url, json={"name": "Synthetic project"}, headers={**auth, "Idempotency-Key": str(uuid4())}
    )
    assert response.status_code == 201
    project_id: str = response.json()["id"]
    return project_id


def assert_milestones(
    left: TestClient,
    right: TestClient,
    url: str,
    peer_url: str,
    left_auth: dict[str, str],
    right_auth: dict[str, str],
) -> None:
    key = str(uuid4())
    headers = {**left_auth, "Idempotency-Key": key}
    payload = {"title": "  Publish draft  ", "due_date": "2092-01-03"}
    assert left.get(url).json() == {"items": [], "next_cursor": None}
    assert left.post(url, json=payload, headers={"Idempotency-Key": key}).status_code == 403
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(left.post, url, json=payload, headers=headers) for _ in range(2)]
        first, replay = [job.result(timeout=10) for job in jobs]
    assert first.status_code == replay.status_code == 201
    item = first.json()
    assert replay.json() == item and item["title"] == "Publish draft"
    assert first.headers["ETag"] == '"1"' and first.headers["Cache-Control"] == "no-store"
    assert (
        left.post(url, json={**payload, "title": "Different"}, headers=headers).status_code == 409
    )
    assert right.get(url).status_code == 404
    assert (
        right.post(url, json=payload, headers={**right_auth, "Idempotency-Key": key}).status_code
        == 404
    )
    endpoint = f"{url}/{item['id']}"
    assert (
        right.patch(
            endpoint, json={"completed": True}, headers={**right_auth, "If-Match": '"1"'}
        ).status_code
        == 404
    )
    assert (
        right.patch(
            f"{peer_url}/{item['id']}",
            json={"completed": True},
            headers={**right_auth, "If-Match": '"1"'},
        ).status_code
        == 404
    )
    assert left.patch(endpoint, json={"completed": True}, headers=left_auth).status_code == 428
    finished = left.patch(
        endpoint, json={"completed": True}, headers={**left_auth, "If-Match": '"1"'}
    )
    assert finished.status_code == 200 and finished.headers["ETag"] == '"2"'
    assert finished.json()["completed_at"] is not None
    assert left.post(url, json=payload, headers=headers).json() == finished.json()
    assert (
        left.patch(
            endpoint, json={"completed": False}, headers={**left_auth, "If-Match": '"1"'}
        ).status_code
        == 409
    )
    reopened = left.patch(
        endpoint, json={"completed": False}, headers={**left_auth, "If-Match": '"2"'}
    )
    assert reopened.status_code == 200 and reopened.json()["completed_at"] is None
    other = left.post(
        url, json={"title": "Second"}, headers={**left_auth, "Idempotency-Key": str(uuid4())}
    )
    assert other.status_code == 201
    page = left.get(url, params={"limit": 1}).json()
    assert page["items"] == [other.json()]
    assert left.get(url, params={"after": page["next_cursor"]}).json()["items"] == [reopened.json()]
