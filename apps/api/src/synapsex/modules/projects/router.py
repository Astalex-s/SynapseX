from datetime import date
from uuid import UUID

from fastapi import APIRouter, Response

from synapsex.api_contract import ApiProblem, problem_responses
from synapsex.identity.router import CsrfHeader, OriginHeader, SessionCookie
from synapsex.identity.service import IdentityService
from synapsex.modules.crm.orders import OrderNotFound
from synapsex.modules.planning.inbox import IdempotencyConflict
from synapsex.modules.planning.router import IdempotencyKey, PageLimit, authorize_workspace
from synapsex.modules.planning.tasks import ProjectUpcomingTask, TaskService

from .access import ProjectNotFound
from .service import Project, ProjectInput, ProjectPage, ProjectService

OVERVIEW_TASK_LIMIT = 5


def project_router(
    identity: IdentityService | None,
    projects: ProjectService | None,
    origin: str,
    tasks: TaskService | None,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/v1/workspaces/{workspace_id}/projects",
        tags=["projects"],
        responses=problem_responses(401, 403, 404, 422, 503),
    )

    def authorize(
        workspace_id: UUID,
        cookie: SessionCookie,
        response: Response,
        mutation: tuple[str | None, str | None] | None = None,
    ) -> tuple[ProjectService, UUID]:
        actor = authorize_workspace(identity, workspace_id, cookie, origin, mutation)
        if projects is None:
            raise ApiProblem(503, "projects_unavailable", "Проекты недоступны")
        response.headers["Cache-Control"] = "no-store"
        return projects, actor

    @router.get("", operation_id="list_projects", responses=problem_responses(400))
    def list_projects(
        workspace_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> ProjectPage:
        service, actor = authorize(workspace_id, cookie, response)
        try:
            return service.list(workspace_id, actor, after, limit)
        except ProjectNotFound as error:
            raise ApiProblem(400, "project_cursor_expired", "Обновите список проектов") from error

    @router.get("/{project_id}", operation_id="get_project")
    def get_project(
        workspace_id: UUID, project_id: UUID, response: Response, cookie: SessionCookie = None
    ) -> Project:
        service, actor = authorize(workspace_id, cookie, response)
        try:
            return service.get(workspace_id, actor, project_id)
        except ProjectNotFound as error:
            raise ApiProblem(404, "project_not_found", "Проект не найден") from error

    @router.get("/{project_id}/upcoming-tasks", operation_id="list_project_upcoming_tasks")
    def upcoming_tasks(
        workspace_id: UUID,
        project_id: UUID,
        day: date,
        response: Response,
        cookie: SessionCookie = None,
    ) -> list[ProjectUpcomingTask]:
        service, actor = authorize(workspace_id, cookie, response)
        try:
            service.get(workspace_id, actor, project_id)
        except ProjectNotFound as error:
            raise ApiProblem(404, "project_not_found", "Проект не найден") from error
        if tasks is None:
            raise ApiProblem(503, "planning_unavailable", "Задачи недоступны")
        return tasks.project_upcoming(workspace_id, actor, project_id, day, OVERVIEW_TASK_LIMIT)

    @router.post(
        "", operation_id="create_project", status_code=201, responses=problem_responses(409)
    )
    def create_project(
        workspace_id: UUID,
        payload: ProjectInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Project:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            return service.create(workspace_id, actor, key, payload)
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже создал другой проект"
            ) from error

    @router.post("/from-order/{order_id}", operation_id="create_project_from_order")
    def create_from_order(
        workspace_id: UUID,
        order_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Project:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            return service.from_order(workspace_id, actor, order_id)
        except (OrderNotFound, ProjectNotFound) as error:
            raise ApiProblem(
                404, "project_source_unavailable", "Заказ или связанный проект недоступен"
            ) from error

    return router
