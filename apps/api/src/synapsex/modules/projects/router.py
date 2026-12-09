from datetime import date
from uuid import UUID

from fastapi import APIRouter, Response

from synapsex.api_contract import ApiProblem, problem_responses
from synapsex.identity.router import CsrfHeader, OriginHeader, SessionCookie
from synapsex.identity.service import IdentityService
from synapsex.modules.crm.orders import OrderNotFound
from synapsex.modules.planning.inbox import IdempotencyConflict, VersionConflict
from synapsex.modules.planning.router import (
    VERSION_HEADERS,
    IdempotencyKey,
    IfMatch,
    PageLimit,
    authorize_workspace,
    read_version_tag,
)
from synapsex.modules.planning.tasks import ProjectUpcomingTask, TaskService

from .access import ProjectNotFound
from .members import ProjectMemberChange, WorkspaceMemberNotFound, change_project_access
from .milestones import (
    InvalidMilestoneCursor,
    Milestone,
    MilestoneChange,
    MilestoneInput,
    MilestoneNotFound,
    MilestonePage,
)
from .portfolio import (
    CaseNotReady,
    CasePublication,
    ConfirmCasePublication,
    Portfolio,
    PortfolioContent,
)
from .service import (
    PortfolioDraft,
    Project,
    ProjectArchive,
    ProjectCompletion,
    ProjectInput,
    ProjectNotCompleted,
    ProjectPage,
    ProjectService,
)

OVERVIEW_TASK_LIMIT = 5


def versioned_milestone(response: Response, item: Milestone) -> Milestone:
    response.headers["ETag"] = f'"{item.version}"'
    return item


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
        archived: bool = False,
    ) -> ProjectPage:
        service, actor = authorize(workspace_id, cookie, response)
        try:
            return service.list(workspace_id, actor, after, limit, archived=archived)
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

    @router.patch(
        "/{project_id}/archive",
        operation_id="set_project_archive",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def set_archive(
        workspace_id: UUID,
        project_id: UUID,
        payload: ProjectArchive,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Project:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            project = service.set_archived(
                workspace_id, actor, project_id, read_version_tag(if_match), payload.archived
            )
        except ProjectNotFound as error:
            raise ApiProblem(404, "project_not_found", "Проект не найден") from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Проект уже изменился") from error
        response.headers["ETag"] = f'"{project.version}"'
        return project

    @router.patch(
        "/{project_id}/completion",
        operation_id="set_project_completion",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def set_completion(
        workspace_id: UUID,
        project_id: UUID,
        payload: ProjectCompletion,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Project:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            project = service.set_completed(
                workspace_id, actor, project_id, read_version_tag(if_match), payload.completed
            )
        except ProjectNotFound as error:
            raise ApiProblem(404, "project_not_found", "Проект не найден") from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Проект уже изменился") from error
        response.headers["ETag"] = f'"{project.version}"'
        return project

    @router.post(
        "/{project_id}/portfolio-draft",
        operation_id="create_portfolio_draft",
        responses=problem_responses(409),
    )
    def portfolio_draft(
        workspace_id: UUID,
        project_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> PortfolioDraft:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            return service.portfolio_draft(workspace_id, actor, project_id)
        except ProjectNotFound as error:
            raise ApiProblem(404, "project_not_found", "Проект не найден") from error
        except ProjectNotCompleted as error:
            raise ApiProblem(409, "project_not_completed", "Сначала завершите проект") from error

    @router.patch(
        "/{project_id}/portfolio-draft",
        operation_id="edit_portfolio_draft",
        responses=problem_responses(400, 409, 428),
    )
    def edit_draft(
        workspace_id: UUID,
        project_id: UUID,
        payload: PortfolioContent,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> int:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            return Portfolio(service.engine).edit(
                workspace_id, actor, project_id, read_version_tag(if_match), payload
            )
        except ProjectNotFound as error:
            raise ApiProblem(404, "case_not_found", "Кейс не найден") from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Черновик уже изменился") from error

    @router.post(
        "/{project_id}/portfolio-publication",
        operation_id="publish_portfolio_case",
        responses=problem_responses(400, 409, 428),
    )
    def publish_case(
        workspace_id: UUID,
        project_id: UUID,
        payload: ConfirmCasePublication,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> CasePublication:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            return Portfolio(service.engine).publish(
                workspace_id, actor, project_id, read_version_tag(if_match)
            )
        except ProjectNotFound as error:
            raise ApiProblem(404, "case_not_found", "Кейс не найден") from error
        except CaseNotReady as error:
            raise ApiProblem(
                409, "case_not_ready", "Завершите проект и заполните текст кейса"
            ) from error
        except VersionConflict as error:
            raise ApiProblem(
                409, "version_conflict", "Черновик изменился после проверки"
            ) from error

    @router.put("/{project_id}/portfolio-publication", operation_id="unpublish_portfolio_case")
    def unpublish_case(
        workspace_id: UUID,
        project_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> None:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            Portfolio(service.engine).unpublish(workspace_id, actor, project_id)
        except ProjectNotFound as error:
            raise ApiProblem(404, "case_not_found", "Кейс не найден") from error

    @router.put("/{project_id}/access", operation_id="change_project_access")
    def update_access(
        workspace_id: UUID,
        project_id: UUID,
        payload: ProjectMemberChange,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> None:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        if identity is None or not identity.verify_current_password(
            actor, payload.password.get_secret_value()
        ):
            raise ApiProblem(403, "reauth_failed", "Текущий пароль не подтверждён")
        try:
            change_project_access(service.engine, workspace_id, actor, project_id, payload)
        except ProjectNotFound as error:
            raise ApiProblem(404, "project_not_found", "Проект не найден") from error
        except WorkspaceMemberNotFound as error:
            raise ApiProblem(
                404, "workspace_member_not_found", "Участник пространства не найден"
            ) from error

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

    @router.get(
        "/{project_id}/milestones",
        operation_id="list_project_milestones",
        responses=problem_responses(400),
    )
    def list_milestones(
        workspace_id: UUID,
        project_id: UUID,
        response: Response,
        cookie: SessionCookie = None,
        after: UUID | None = None,
        limit: PageLimit = 25,
    ) -> MilestonePage:
        service, actor = authorize(workspace_id, cookie, response)
        try:
            return service.milestones.list(workspace_id, actor, project_id, after, limit)
        except ProjectNotFound as error:
            raise ApiProblem(404, "project_not_found", "Проект не найден") from error
        except InvalidMilestoneCursor as error:
            raise ApiProblem(400, "milestone_cursor_expired", "Обновите список этапов") from error

    @router.post(
        "/{project_id}/milestones",
        operation_id="create_project_milestone",
        status_code=201,
        responses={**problem_responses(409), 201: {"headers": VERSION_HEADERS}},
    )
    def create_milestone(
        workspace_id: UUID,
        project_id: UUID,
        payload: MilestoneInput,
        key: IdempotencyKey,
        response: Response,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Milestone:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            item = service.milestones.create(workspace_id, actor, project_id, key, payload)
        except ProjectNotFound as error:
            raise ApiProblem(404, "project_not_found", "Проект не найден") from error
        except IdempotencyConflict as error:
            raise ApiProblem(
                409, "idempotency_conflict", "Этот запрос уже создал другой этап"
            ) from error
        return versioned_milestone(response, item)

    @router.patch(
        "/{project_id}/milestones/{milestone_id}",
        operation_id="update_project_milestone",
        responses={**problem_responses(400, 409, 428), 200: {"headers": VERSION_HEADERS}},
    )
    def update_milestone(
        workspace_id: UUID,
        project_id: UUID,
        milestone_id: UUID,
        payload: MilestoneChange,
        response: Response,
        if_match: IfMatch = None,
        cookie: SessionCookie = None,
        request_origin: OriginHeader = None,
        csrf: CsrfHeader = None,
    ) -> Milestone:
        service, actor = authorize(workspace_id, cookie, response, (request_origin, csrf))
        try:
            item = service.milestones.change(
                workspace_id,
                actor,
                project_id,
                milestone_id,
                read_version_tag(if_match),
                payload.completed,
            )
        except (ProjectNotFound, MilestoneNotFound) as error:
            raise ApiProblem(404, "milestone_not_found", "Этап не найден") from error
        except VersionConflict as error:
            raise ApiProblem(409, "version_conflict", "Этап уже изменился") from error
        return versioned_milestone(response, item)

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
