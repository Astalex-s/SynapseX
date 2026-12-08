import re
from datetime import date, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Response
from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from synapsex.api_contract import ApiProblem, UtcDateTime, problem_responses
from synapsex.identity.router import (
    CsrfHeader,
    OriginHeader,
    SessionCookie,
    require_csrf,
    require_origin,
    require_session,
)
from synapsex.identity.service import IdentityService
from synapsex.modules.notifications.reminders import (
    NotificationCursorExpired,
    NotificationPage,
    ReminderService,
    ReminderTaskClosed,
    ReminderTaskNotFound,
    ReminderTime,
    ReminderTimeInPast,
)
from synapsex.modules.projects.access import ProjectNotFound

from .calendar_events import (
    CalendarEvent,
    CalendarEventNotFound,
    CalendarEventPage,
    CalendarEventService,
    CalendarOccurrenceNotFound,
    EventInput,
    EventReminder,
    EventReminderTimeInPast,
    FutureOccurrencesChange,
    InvalidEventCursor,
    InvalidSeriesBoundary,
    OccurrenceChange,
)
from .focus import (
    FocusCommand,
    FocusCorrectionInput,
    FocusCorrectionPage,
    FocusHistory,
    FocusService,
    FocusSession,
    FocusSessionNotFound,
    FocusStart,
    FocusTaskNotFound,
    InvalidFocusCursor,
    InvalidFocusTransition,
)
from .inbox import (
    IdempotencyConflict,
    InboxItem,
    InboxKind,
    InboxNotFound,
    InboxPage,
    InboxService,
    VersionConflict,
    decode_cursor,
    validate_link,
)
from .tasks import (
    ArchivedTask,
    InvalidTaskCursor,
    InvalidTaskParent,
    Task,
    TaskBatch,
    TaskDetails,
    TaskHierarchyCycle,
    TaskNotFound,
    TaskOptions,
    TaskPage,
    TaskPriority,
    TaskProject,
    TaskService,
    TaskSort,
    TaskStatus,
)

PageLimit = Annotated[int, Query(ge=1, le=100)]
PageCursor = Annotated[str | None, Query(max_length=180)]
TagFilter = Annotated[str | None, Query(min_length=1, max_length=32)]
IdempotencyKey = Annotated[UUID, Header(alias="Idempotency-Key")]
IfMatch = Annotated[str | None, Header(alias="If-Match", max_length=32)]
VersionTag = re.compile(r'"([1-9][0-9]{0,18})"')
MAX_DATABASE_VERSION = 2**63 - 1
EDIT_ROLES = {"owner", "admin", "member"}
VERSION_HEADERS = {
    "ETag": {
        "description": "Сильный ETag версии записи для следующего If-Match",
        "schema": {"type": "string", "example": '"1"'},
    }
}


class InboxInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    kind: InboxKind | None = None

    @field_validator("body")
    @classmethod
    def reject_null(cls, body: str) -> str:
        if "\x00" in body:
            raise ValueError("Text cannot contain a null character")
        return body


def read_version_tag(value: str | None) -> int:
    if value is None:
        raise ApiProblem(428, "if_match_required", "Укажите версию записи в If-Match")
    match = VersionTag.fullmatch(value)
    if match is None or int(match[1]) > MAX_DATABASE_VERSION:
        raise ApiProblem(400, "invalid_if_match", "Ожидается одна версия записи в кавычках")
    return int(match[1])


def with_version[T: InboxItem | Task | CalendarEvent | FocusSession](
    response: Response, item: T
) -> T:
    response.headers["ETag"] = f'"{item.version}"'
    response.headers["Cache-Control"] = "no-store"
    return item


def missing_item() -> ApiProblem:
    return ApiProblem(404, "inbox_item_not_found", "Запись не найдена")


def authorize_workspace(
    identity: IdentityService | None,
    workspace_id: UUID,
    cookie: str | None,
    origin: str,
    mutation: tuple[str | None, str | None] | None = None,
) -> UUID:
    token, user = require_session(identity, cookie)
    if identity is None:
        raise ApiProblem(503, "planning_unavailable", "Планировщик недоступен")
    if mutation is not None:
        require_origin(mutation[0], origin)
        require_csrf(token, mutation[1])
    membership = identity.visible_workspaces(user.user_id, workspace_id=workspace_id)
    if not membership:
        raise ApiProblem(404, "workspace_not_found", "Рабочее пространство не найдено")
    if mutation is not None and membership[0].role not in EDIT_ROLES:
        raise ApiProblem(403, "workspace_read_only", "У вас нет права изменять записи")
    return user.user_id


def inbox_router(
    identity: IdentityService | None, inbox: InboxService | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}/inbox",
        tags=["inbox"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def authorize(
        workspace_id: UUID,
        cookie: str | None,
        mutation: tuple[str | None, str | None] | None = None,
    ) -> tuple[InboxService, UUID]:
        actor_id = authorize_workspace(identity, workspace_id, cookie, origin, mutation)
        if inbox is None:
            raise ApiProblem(503, "inbox_unavailable", "Входящие недоступны")
        return inbox, actor_id

    @router.get("", operation_id="list_inbox_items", responses=problem_responses(400))
    def list_items(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        limit: PageLimit = 25,
        cursor: PageCursor = None,
    ) -> InboxPage:
        service, _ = authorize(workspace_id, cookie)
        try:
            after = decode_cursor(cursor, workspace_id) if cursor is not None else None
        except ValueError as error:
            raise ApiProblem(400, "invalid_cursor", "Недействительный курсор списка") from error
        response.headers["Cache-Control"] = "no-store"
        return service.list(workspace_id, limit, after)

    @router.post(
        "",
        operation_id="create_inbox_item",
        status_code=201,
        responses={
            **problem_responses(409),
            201: {
                "headers": {
                    **VERSION_HEADERS,
                    "Location": {
                        "description": "Относительный URL созданной записи",
                        "schema": {"type": "string"},
                    },
                },
            },
        },
    )
    def create_item(
        workspace_id: UUID,
        payload: InboxInput,
        response: Response,
        idempotency_key: IdempotencyKey,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> InboxItem:
        service, user_id = authorize(workspace_id, cookie, (request_origin, csrf))
        try:
            kind = payload.kind or "text"
            body = validate_link(payload.body) if kind == "link" else payload.body
            item = service.create(workspace_id, user_id, idempotency_key, body, kind)
        except ValueError as error:
            raise ApiProblem(422, "invalid_inbox_link", str(error)) from error
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот ключ уже использован для другого текста"
            ) from error
        response.headers["Location"] = f"/api/v1/workspaces/{workspace_id}/inbox/{item.id}"
        return with_version(response, item)

    @router.get(
        "/{item_id}", operation_id="get_inbox_item", responses={200: {"headers": VERSION_HEADERS}}
    )
    def get_item(
        workspace_id: UUID,
        item_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
    ) -> InboxItem:
        service, _ = authorize(workspace_id, cookie)
        try:
            return with_version(response, service.get(workspace_id, item_id))
        except InboxNotFound as error:
            raise missing_item() from error

    @router.patch(
        "/{item_id}",
        operation_id="update_inbox_item",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def update_item(
        workspace_id: UUID,
        item_id: UUID,
        payload: InboxInput,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> InboxItem:
        service, _ = authorize(workspace_id, cookie, (request_origin, csrf))
        try:
            item = service.change(
                workspace_id, item_id, read_version_tag(if_match), payload.body, payload.kind
            )
        except ValueError as error:
            raise ApiProblem(422, "invalid_inbox_link", str(error)) from error
        except InboxNotFound as error:
            raise missing_item() from error
        except VersionConflict as error:
            raise ApiProblem(
                409, "version_conflict", "Запись уже изменилась. Загрузите текущую версию"
            ) from error
        return with_version(response, item)

    return router


class TaskChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: TaskStatus
    due_date: date | None


class TaskBatchResult(BaseModel):
    changed: int


def archived_task_problem() -> ApiProblem:
    return ApiProblem(409, "task_archived", "Восстановите задачу перед редактированием")


def focus_router(
    identity: IdentityService | None, focus: FocusService | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}/focus",
        tags=["focus"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def service() -> FocusService:
        if focus is None:
            raise ApiProblem(503, "focus_unavailable", "Таймер недоступен")
        return focus

    @router.get("", operation_id="get_focus_session")
    def latest(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
    ) -> FocusSession | None:
        actor = authorize_workspace(identity, workspace_id, cookie, origin)
        current = service().latest(workspace_id, actor)
        response.headers["Cache-Control"] = "no-store"
        return with_version(response, current) if current else None

    @router.get("/history", operation_id="list_focus_history", responses=problem_responses(400))
    def history(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> FocusHistory:
        actor = authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            page = service().history(workspace_id, actor, after, limit)
        except InvalidFocusCursor as error:
            raise ApiProblem(400, "focus_cursor_expired", "Обновите историю сессий") from error
        response.headers["Cache-Control"] = "no-store"
        return page

    @router.get("/{session_id}", operation_id="get_focus_session_by_id")
    def get_focus(
        workspace_id: UUID,
        session_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
    ) -> FocusSession:
        actor = authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            current = service().get(workspace_id, actor, session_id)
        except FocusSessionNotFound as error:
            raise ApiProblem(404, "focus_not_found", "Сессия не найдена") from error
        return with_version(response, current)

    @router.get("/{session_id}/corrections", operation_id="list_focus_corrections")
    def corrections(
        workspace_id: UUID,
        session_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: Annotated[int | None, Query(ge=1, le=MAX_DATABASE_VERSION)] = None,
        limit: PageLimit = 25,
    ) -> FocusCorrectionPage:
        actor = authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            page = service().corrections(workspace_id, actor, session_id, after, limit)
        except FocusSessionNotFound as error:
            raise ApiProblem(404, "focus_not_found", "Сессия не найдена") from error
        response.headers["Cache-Control"] = "no-store"
        return page

    @router.patch(
        "/{session_id}/corrections",
        operation_id="correct_focus_time",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def correct(
        workspace_id: UUID,
        session_id: UUID,
        payload: FocusCorrectionInput,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> FocusSession:
        actor = authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            current = service().correct(
                workspace_id, actor, session_id, read_version_tag(if_match), payload.seconds
            )
        except FocusSessionNotFound as error:
            raise ApiProblem(404, "focus_not_found", "Сессия не найдена") from error
        except InvalidFocusTransition as error:
            raise ApiProblem(409, "focus_not_finished", "Сначала завершите сессию") from error
        except VersionConflict as error:
            raise ApiProblem(
                409, "focus_state_conflict", "Сессия изменилась. Обновите историю"
            ) from error
        return with_version(response, current)

    @router.post(
        "",
        operation_id="start_focus_session",
        status_code=201,
        responses={**problem_responses(409), 201: {"headers": VERSION_HEADERS}},
    )
    def start_focus(
        workspace_id: UUID,
        payload: FocusStart,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> FocusSession:
        actor = authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            current = service().start(workspace_id, actor, key, payload)
        except FocusTaskNotFound as error:
            raise ApiProblem(404, "task_not_found", "Открытая задача не найдена") from error
        except InvalidFocusTransition as error:
            raise ApiProblem(
                409, "focus_already_active", "Сначала завершите текущую сессию"
            ) from error
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже создал другую сессию"
            ) from error
        return with_version(response, current)

    @router.patch(
        "/{session_id}",
        operation_id="change_focus_session",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def change_focus(
        workspace_id: UUID,
        session_id: UUID,
        payload: FocusCommand,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> FocusSession:
        actor = authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            current = service().change(
                workspace_id, actor, session_id, read_version_tag(if_match), payload.action
            )
        except FocusSessionNotFound as error:
            raise ApiProblem(404, "focus_not_found", "Сессия не найдена") from error
        except (InvalidFocusTransition, VersionConflict) as error:
            raise ApiProblem(
                409, "focus_state_conflict", "Таймер изменился. Обновите состояние"
            ) from error
        return with_version(response, current)

    return router


def reminder_router(
    identity: IdentityService | None, reminders: ReminderService | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}",
        tags=["reminders"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def service() -> ReminderService:
        if reminders is None:
            raise ApiProblem(503, "reminders_unavailable", "Напоминания недоступны")
        return reminders

    @router.get("/tasks/{task_id}/reminder", operation_id="get_task_reminder")
    def get_reminder(
        workspace_id: UUID,
        task_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
    ) -> ReminderTime:
        actor = authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            reminder = service().get(workspace_id, actor, task_id)
        except ReminderTaskNotFound as error:
            raise ApiProblem(404, "task_not_found", "Задача не найдена") from error
        response.headers["Cache-Control"] = "no-store"
        return reminder

    @router.put(
        "/tasks/{task_id}/reminder",
        operation_id="set_task_reminder",
        responses=problem_responses(409),
    )
    def set_reminder(
        workspace_id: UUID,
        task_id: UUID,
        payload: ReminderTime,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> ReminderTime:
        actor = authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            reminder = service().schedule(workspace_id, actor, task_id, payload.scheduled_at)
        except ReminderTaskNotFound as error:
            raise ApiProblem(404, "task_not_found", "Задача не найдена") from error
        except ReminderTaskClosed as error:
            raise ApiProblem(
                409, "task_closed", "Напоминание доступно для открытой задачи"
            ) from error
        except ReminderTimeInPast as error:
            raise ApiProblem(422, "reminder_in_past", "Выберите будущее время") from error
        response.headers["Cache-Control"] = "no-store"
        return reminder

    @router.get(
        "/notifications", operation_id="list_notifications", responses=problem_responses(400)
    )
    def notifications(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> NotificationPage:
        actor = authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            page = service().notifications(workspace_id, actor, after, limit)
        except NotificationCursorExpired as error:
            raise ApiProblem(
                400, "notification_cursor_expired", "Обновите список уведомлений"
            ) from error
        response.headers["Cache-Control"] = "no-store"
        return page

    return router


def calendar_event_router(
    identity: IdentityService | None, events: CalendarEventService | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}/calendar/events",
        tags=["calendar"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def service() -> CalendarEventService:
        if events is None:
            raise ApiProblem(503, "events_unavailable", "События недоступны")
        return events

    @router.get("/{event_id}/reminder", operation_id="get_event_reminder")
    def get_event_reminder(
        workspace_id: UUID,
        event_id: UUID,
        response: Response,
        original_starts_at: UtcDateTime | None = None,
        cookie: SessionCookie = None,
    ) -> EventReminder:
        actor = authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            result = service().reminder(workspace_id, actor, event_id, original_starts_at)
        except (CalendarEventNotFound, CalendarOccurrenceNotFound) as error:
            raise ApiProblem(404, "event_not_found", "Событие не найдено") from error
        response.headers["Cache-Control"] = "no-store"
        return result

    @router.put("/{event_id}/reminder", operation_id="set_event_reminder")
    def set_event_reminder(
        workspace_id: UUID,
        event_id: UUID,
        payload: EventReminder,
        response: Response,
        original_starts_at: UtcDateTime | None = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> EventReminder:
        actor = authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            result = service().reminder(workspace_id, actor, event_id, original_starts_at, payload)
        except (CalendarEventNotFound, CalendarOccurrenceNotFound) as error:
            raise ApiProblem(404, "event_not_found", "Событие не найдено") from error
        except EventReminderTimeInPast as error:
            raise ApiProblem(
                422, "reminder_in_past", "Выберите время напоминания, которое ещё не наступило"
            ) from error
        response.headers["Cache-Control"] = "no-store"
        return result

    @router.get("", operation_id="list_calendar_events", responses=problem_responses(400))
    def list_events(
        workspace_id: UUID,
        start: UtcDateTime,
        end: UtcDateTime,
        response: Response,
        cookie: SessionCookie = None,
        after: PageCursor = None,
        limit: PageLimit = 25,
    ) -> CalendarEventPage:
        authorize_workspace(identity, workspace_id, cookie, origin)
        # A six-week local calendar can exceed 42 UTC days at an offset transition.
        if not timedelta(0) < end - start <= timedelta(days=43):
            raise ApiProblem(422, "invalid_calendar_range", "Укажите период до шести недель")
        try:
            page = service().list_period(workspace_id, start, end, after, limit)
        except InvalidEventCursor as error:
            raise ApiProblem(400, "invalid_event_cursor", "Обновите список событий") from error
        response.headers["Cache-Control"] = "no-store"
        return page

    @router.post(
        "",
        operation_id="create_calendar_event",
        status_code=201,
        responses={**problem_responses(409), 201: {"headers": VERSION_HEADERS}},
    )
    def create_event(
        workspace_id: UUID,
        payload: EventInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> CalendarEvent:
        authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            event = service().create(workspace_id, key, payload)
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже создал другое событие"
            ) from error
        return with_version(response, event)

    @router.patch(
        "/{event_id}",
        operation_id="update_calendar_event",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def update_event(
        workspace_id: UUID,
        event_id: UUID,
        payload: EventInput,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> CalendarEvent:
        authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            event = service().change(workspace_id, event_id, read_version_tag(if_match), payload)
        except CalendarEventNotFound as error:
            raise ApiProblem(404, "event_not_found", "Событие не найдено") from error
        except InvalidSeriesBoundary as error:
            raise ApiProblem(
                422, "invalid_series_boundary", "Начало выходит за границу этой части серии"
            ) from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Событие уже изменилось") from error
        return with_version(response, event)

    @router.patch(
        "/{event_id}/occurrence",
        operation_id="update_calendar_occurrence",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def update_occurrence(
        workspace_id: UUID,
        event_id: UUID,
        payload: OccurrenceChange,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> CalendarEvent:
        authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            event = service().change_occurrence(
                workspace_id, event_id, read_version_tag(if_match), payload
            )
        except (CalendarEventNotFound, CalendarOccurrenceNotFound) as error:
            raise ApiProblem(404, "occurrence_not_found", "Повтор не найден") from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Серия уже изменилась") from error
        return with_version(response, event)

    @router.patch(
        "/{event_id}/future",
        operation_id="update_future_calendar_occurrences",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def update_future(
        workspace_id: UUID,
        event_id: UUID,
        payload: FutureOccurrencesChange,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> CalendarEvent:
        authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            event = service().change_future(
                workspace_id, event_id, read_version_tag(if_match), payload
            )
        except (CalendarEventNotFound, CalendarOccurrenceNotFound) as error:
            raise ApiProblem(404, "occurrence_not_found", "Повтор не найден") from error
        except InvalidSeriesBoundary as error:
            raise ApiProblem(
                422,
                "invalid_series_boundary",
                "Укажите начало в день выбранного повтора или позже, "
                "в границах этой части серии и в её часовом поясе",
            ) from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Серия уже изменилась") from error
        return with_version(response, event)

    return router


def task_router(
    identity: IdentityService | None, tasks: TaskService | None, origin: str
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}",
        tags=["tasks"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def service() -> TaskService:
        if tasks is None:
            raise ApiProblem(503, "tasks_unavailable", "Задачи недоступны")
        return tasks

    @router.post(
        "/inbox/{entry_id}/task",
        operation_id="convert_inbox_to_task",
        responses={200: {"headers": VERSION_HEADERS}},
    )
    def convert(
        workspace_id: UUID,
        entry_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Task:
        authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            return with_version(response, service().from_inbox(workspace_id, entry_id))
        except InboxNotFound as error:
            raise missing_item() from error

    @router.get("/tasks/today", operation_id="list_today_tasks")
    def today(
        workspace_id: UUID,
        day: date,
        response: Response,
        cookie: SessionCookie = None,
        include_completed: bool = False,
        after: UUID | None = None,
        limit: PageLimit = 25,
        priority: TaskPriority | None = None,
        tag: TagFilter = None,
    ) -> TaskPage:
        authorize_workspace(identity, workspace_id, cookie, origin)
        response.headers["Cache-Control"] = "no-store"
        return service().list_today(
            workspace_id, day, include_completed, after, limit, priority, tag
        )

    @router.get(
        "/tasks/upcoming", operation_id="list_upcoming_tasks", responses=problem_responses(400)
    )
    def upcoming(
        workspace_id: UUID,
        day: date,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> TaskPage:
        authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            page = service().list_upcoming(workspace_id, day, after, limit)
        except InvalidTaskCursor as error:
            raise ApiProblem(400, "invalid_task_cursor", "Обновите список задач") from error
        response.headers["Cache-Control"] = "no-store"
        return page

    @router.get("/tasks/calendar", operation_id="list_calendar_tasks")
    def calendar(
        workspace_id: UUID,
        start: date,
        end: date,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> TaskPage:
        authorize_workspace(identity, workspace_id, cookie, origin)
        # The longest displayed month spans six full weeks including adjacent dates.
        if not 1 <= (end - start).days <= 42:
            raise ApiProblem(422, "invalid_calendar_range", "Укажите период от 1 до 42 дней")
        response.headers["Cache-Control"] = "no-store"
        return service().list_calendar(workspace_id, start, end, after, limit)

    @router.get("/tasks/options", operation_id="list_task_parent_options")
    def task_options(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
        open_only: bool = False,
    ) -> TaskOptions:
        authorize_workspace(identity, workspace_id, cookie, origin)
        response.headers["Cache-Control"] = "no-store"
        return service().options(workspace_id, after, limit, open_only=open_only)

    @router.get("/tasks", operation_id="list_tasks", responses=problem_responses(400))
    def list_tasks(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        archived: bool = False,
        sort: TaskSort = "newest",
        after: UUID | None = None,
        limit: PageLimit = 25,
        priority: TaskPriority | None = None,
        tag: TagFilter = None,
    ) -> TaskPage:
        authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            page = service().list_all(workspace_id, archived, sort, after, limit, priority, tag)
        except InvalidTaskCursor as error:
            raise ApiProblem(400, "invalid_task_cursor", "Обновите список задач") from error
        response.headers["Cache-Control"] = "no-store"
        return page

    @router.post("/tasks/bulk", operation_id="bulk_update_tasks", responses=problem_responses(409))
    def bulk_tasks(
        workspace_id: UUID,
        payload: TaskBatch,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> TaskBatchResult:
        authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            changed = service().bulk(workspace_id, payload)
        except TaskNotFound as error:
            raise ApiProblem(404, "task_not_found", "Одна из задач недоступна") from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Одна из задач уже изменилась") from error
        except ArchivedTask as error:
            raise archived_task_problem() from error
        response.headers["Cache-Control"] = "no-store"
        return TaskBatchResult(changed=changed)

    @router.get(
        "/tasks/{task_id}", operation_id="get_task", responses={200: {"headers": VERSION_HEADERS}}
    )
    def get_task(
        workspace_id: UUID,
        task_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
    ) -> Task:
        authorize_workspace(identity, workspace_id, cookie, origin)
        try:
            return with_version(response, service().get(workspace_id, task_id))
        except TaskNotFound as error:
            raise ApiProblem(404, "task_not_found", "Задача не найдена") from error

    @router.get("/tasks/{task_id}/project", operation_id="get_task_project")
    def get_task_project(
        workspace_id: UUID,
        task_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
    ) -> TaskProject | None:
        actor = authorize_workspace(identity, workspace_id, cookie, origin)
        response.headers["Cache-Control"] = "no-store"
        try:
            return service().get_project(workspace_id, actor, task_id)
        except TaskNotFound as error:
            raise ApiProblem(404, "task_not_found", "Задача не найдена") from error

    @router.patch(
        "/tasks/{task_id}/details",
        operation_id="update_task_details",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def edit_task(
        workspace_id: UUID,
        task_id: UUID,
        payload: TaskDetails,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Task:
        actor = authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            return with_version(
                response,
                service().edit_details(
                    workspace_id, task_id, read_version_tag(if_match), payload, actor
                ),
            )
        except TaskNotFound as error:
            raise ApiProblem(404, "task_not_found", "Задача не найдена") from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Задача уже изменилась") from error
        except ProjectNotFound as error:
            raise ApiProblem(404, "task_project_unavailable", "Проект недоступен") from error
        except InvalidTaskParent as error:
            raise ApiProblem(
                422, "invalid_task_parent", "Родительская задача недоступна"
            ) from error
        except TaskHierarchyCycle as error:
            raise ApiProblem(422, "task_hierarchy_cycle", "Связь создаёт цикл в задачах") from error
        except ArchivedTask as error:
            raise archived_task_problem() from error

    @router.patch(
        "/tasks/{task_id}",
        operation_id="update_task_schedule",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def change(
        workspace_id: UUID,
        task_id: UUID,
        payload: TaskChange,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Task:
        authorize_workspace(identity, workspace_id, cookie, origin, (request_origin, csrf))
        try:
            return with_version(
                response,
                service().change(
                    workspace_id,
                    task_id,
                    read_version_tag(if_match),
                    payload.status,
                    payload.due_date,
                ),
            )
        except TaskNotFound as error:
            raise ApiProblem(404, "task_not_found", "Задача не найдена") from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Задача уже изменилась") from error
        except ArchivedTask as error:
            raise archived_task_problem() from error

    return router
