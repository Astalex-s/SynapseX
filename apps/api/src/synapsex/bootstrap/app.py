from datetime import timedelta
from os import environ
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, Response
from pydantic import BaseModel
from sqlalchemy import create_engine

from synapsex.api_contract import ApiProblem, problem_responses, register_problem_handlers
from synapsex.identity.database import database_url
from synapsex.identity.router import identity_router
from synapsex.identity.service import IdentityService
from synapsex.modules.ai.conversation_router import conversation_router
from synapsex.modules.ai.conversations import Conversations
from synapsex.modules.ai.router import generation_router
from synapsex.modules.crm.clients import ClientService
from synapsex.modules.crm.orders import OrderService
from synapsex.modules.crm.router import client_router, order_router
from synapsex.modules.files.quarantine import Quarantine
from synapsex.modules.files.router import files_router
from synapsex.modules.files.scanner import ClamScanner
from synapsex.modules.knowledge.article_router import article_router
from synapsex.modules.knowledge.articles import Articles
from synapsex.modules.knowledge.notes import Notes
from synapsex.modules.knowledge.router import note_router
from synapsex.modules.knowledge.search import search_router
from synapsex.modules.notifications.reminders import ReminderService
from synapsex.modules.planning.calendar_events import CalendarEventService
from synapsex.modules.planning.focus import FocusService
from synapsex.modules.planning.inbox import InboxService
from synapsex.modules.planning.router import (
    calendar_event_router,
    focus_router,
    inbox_router,
    reminder_router,
    task_router,
)
from synapsex.modules.planning.tasks import TaskService
from synapsex.modules.projects.access import ProjectNotFound
from synapsex.modules.projects.portfolio import Portfolio, PublishedCase
from synapsex.modules.projects.router import project_router
from synapsex.modules.projects.service import ProjectService
from synapsex.modules.security.encryption import Keyring
from synapsex.modules.security.router import vault_router
from synapsex.modules.security.vault import Vault

app = FastAPI(
    title="SynapseX API",
    version="0.1.0",
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)

identity_database = database_url()
public_origin = environ.get("SYNAPSEX_PUBLIC_ORIGIN", "https://localhost")
session_lifetime = timedelta(hours=12)
engine = (
    create_engine(identity_database, pool_pre_ping=True, hide_parameters=True)
    if identity_database
    else None
)
identity = IdentityService(engine, session_lifetime) if engine is not None else None
inbox = InboxService(engine) if engine is not None else None
tasks = TaskService(engine) if engine is not None else None
events = CalendarEventService(engine) if engine is not None else None
reminders = ReminderService(engine) if engine is not None else None
focus = FocusService(engine) if engine is not None else None
orders = OrderService(engine) if engine is not None else None
clients = ClientService(engine) if engine is not None else None
projects = ProjectService(engine, orders) if engine is not None and orders is not None else None
key_file = environ.get("SYNAPSEX_VAULT_KEY_FILE")
vault = Vault(engine, Keyring.from_file(key_file)) if engine is not None and key_file else None
register_problem_handlers(app)
app.include_router(identity_router(identity, public_origin))
app.include_router(generation_router(identity, None, public_origin))
app.include_router(
    conversation_router(
        identity, Conversations(engine) if engine is not None else None, public_origin
    )
)
app.include_router(inbox_router(identity, inbox, public_origin))
app.include_router(task_router(identity, tasks, public_origin))
app.include_router(calendar_event_router(identity, events, public_origin))
app.include_router(reminder_router(identity, reminders, public_origin))
app.include_router(focus_router(identity, focus, public_origin))
app.include_router(order_router(identity, orders, public_origin))
app.include_router(client_router(identity, clients, public_origin))
app.include_router(
    note_router(identity, Notes(engine) if engine is not None else None, public_origin)
)
app.include_router(project_router(identity, projects, public_origin, tasks))
app.include_router(search_router(identity, engine, public_origin))
quarantine_root = environ.get("SYNAPSEX_QUARANTINE_ROOT")
scanner_host = environ.get("SYNAPSEX_CLAMD_HOST")
scanner = ClamScanner(scanner_host) if scanner_host else None
file_retention_days = environ.get("SYNAPSEX_FILE_RETENTION_DAYS", "")
file_retention = timedelta(days=int(file_retention_days)) if file_retention_days else None
if file_retention is not None and file_retention.days < 1:
    raise ValueError("SYNAPSEX_FILE_RETENTION_DAYS must be a positive number of days")
quarantine = (
    Quarantine(engine, Path(quarantine_root), scanner, retention=file_retention)
    if engine is not None and quarantine_root
    else None
)
app.include_router(files_router(identity, quarantine, public_origin))
app.include_router(
    article_router(identity, Articles(engine) if engine is not None else None, public_origin)
)
app.include_router(vault_router(identity, vault, public_origin))


@app.get(
    "/api/v1/portfolio/{case_id}",
    operation_id="get_published_case",
    responses=problem_responses(404, 503),
)
def get_published_case(case_id: UUID, response: Response) -> PublishedCase:
    if engine is None:
        raise ApiProblem(503, "portfolio_unavailable", "Портфолио недоступно")
    response.headers["Cache-Control"] = "no-store"
    try:
        return Portfolio(engine).get_public(case_id)
    except ProjectNotFound as error:
        raise ApiProblem(404, "case_not_found", "Кейс не найден") from error


class HealthResponse(BaseModel):
    status: Literal["ok"]


# Liveness is public and deliberately contains no workspace or dependency data.
@app.get("/api/v1/health", operation_id="get_api_health", response_model=HealthResponse)
def health(response: Response) -> HealthResponse:
    response.headers["Cache-Control"] = "no-store"
    return HealthResponse(status="ok")
