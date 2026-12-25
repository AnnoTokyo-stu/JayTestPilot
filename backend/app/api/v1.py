"""v1 路由。项目、环境与任务查询/提交/审批。"""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, Response
from sqlalchemy.orm import Session

from app import execution, services
from app.core.config import get_settings
from app.core.errors import PermissionDenied, ValidationFailed
from app.core.logging import request_id_var
from app.db import session_scope
from app.models import DEFAULT_ORGANIZATION_ID, EnvironmentSnapshot
from app.schemas import (
    ApprovalCreate,
    ApprovalOut,
    EnvironmentCreate,
    EnvironmentOut,
    EnvironmentUpdate,
    Page,
    ProjectCreate,
    ProjectOut,
    TaskCreate,
    TaskOut,
)
from app.security.access import (
    EnterpriseIdentity,
    actor,
    authorize_organization,
    current_identity,
    require_default_project,
)

router = APIRouter()

Db = Annotated[Session, Depends(session_scope)]
PageNo = Annotated[int, Query(ge=1)]
PageSize = Annotated[int, Query(ge=1, le=200)]

def _task_out(session: Session, task) -> TaskOut:
    snapshot_version = session.get(
        EnvironmentSnapshot, task.environment_snapshot_id
    ).environment_version
    approval = services.get_approval(session, task.id)
    out = TaskOut.model_validate(task)
    out.run_ids = (
        execution.run_ids(session, task.id) if task.preflight_id or task.web_artifact_id
        or task.task_type == "postman_plan_run" else []
    )
    out.environment_version = snapshot_version
    out.approval = ApprovalOut.model_validate(approval) if approval else None
    return out


@router.get("/projects", response_model=Page[ProjectOut])
def list_projects(session: Db, page: PageNo = 1, page_size: PageSize = 20) -> Page[ProjectOut]:
    identity = current_identity.get()
    rows, total = services.list_projects(
        session, page, page_size, project_ids=identity.project_scope,
        organization_id=None if isinstance(identity, EnterpriseIdentity) else DEFAULT_ORGANIZATION_ID,
    )
    return Page(items=[ProjectOut.model_validate(r) for r in rows], page=page, page_size=page_size, total=total)


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(session: Db, body: ProjectCreate) -> ProjectOut:
    identity = current_identity.get()
    if isinstance(identity, EnterpriseIdentity):
        if body.organization_id is None:
            raise ValidationFailed("organization_id is required in enterprise mode")
        authorize_organization(identity, body.organization_id, admin=True)
    elif body.organization_id not in {None, DEFAULT_ORGANIZATION_ID}:
        raise PermissionDenied("Enterprise access mode is required to create projects in this organization")
    project = services.create_project(session, body, actor=actor(), request_id=request_id_var.get())
    return ProjectOut.model_validate(project)


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(session: Db, project_id: str) -> ProjectOut:
    return ProjectOut.model_validate(services.get_project(session, project_id))


@router.get("/projects/{project_id}/environments", response_model=Page[EnvironmentOut])
def list_environments(
    session: Db, project_id: str, page: PageNo = 1, page_size: PageSize = 20
) -> Page[EnvironmentOut]:
    rows, total = services.list_environments(session, project_id, page, page_size)
    return Page(
        items=[EnvironmentOut.model_validate(r) for r in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.post("/projects/{project_id}/environments", response_model=EnvironmentOut, status_code=201)
def create_environment(session: Db, project_id: str, body: EnvironmentCreate) -> EnvironmentOut:
    environment = services.create_environment(
        session, project_id, body, actor=actor(), request_id=request_id_var.get()
    )
    return EnvironmentOut.model_validate(environment)


@router.get("/environments/{environment_id}", response_model=EnvironmentOut)
def get_environment(
    session: Db, environment_id: str, project_id: str | None = None
) -> EnvironmentOut:
    environment = services.get_environment(session, environment_id, project_id=project_id)
    if project_id is None:
        require_default_project(environment.project_id)
    return EnvironmentOut.model_validate(environment)


@router.patch("/environments/{environment_id}", response_model=EnvironmentOut)
def update_environment(
    session: Db, environment_id: str, body: EnvironmentUpdate, project_id: str
) -> EnvironmentOut:
    """写操作必须带项目上下文，归属不符返回 403 PROJECT_SCOPE_MISMATCH。"""
    environment = services.update_environment(
        session,
        environment_id,
        body,
        project_id=project_id,
        actor=actor(),
        request_id=request_id_var.get(),
    )
    return EnvironmentOut.model_validate(environment)


@router.get("/tasks", response_model=Page[TaskOut])
def list_tasks(
    session: Db,
    project_id: str | None = None,
    status: str | None = None,
    task_type: str | None = None,
    page: PageNo = 1,
    page_size: PageSize = 20,
) -> Page[TaskOut]:
    identity = current_identity.get()
    rows, total = services.list_tasks(
        session,
        project_id=project_id,
        status=status,
        task_type=task_type,
        page=page,
        page_size=page_size,
        project_ids=identity.project_scope if isinstance(identity, EnterpriseIdentity) else None,
    )
    return Page(
        items=[_task_out(session, r) for r in rows], page=page, page_size=page_size, total=total
    )


@router.post("/tasks", response_model=TaskOut)
def submit_task(
    session: Db,
    body: TaskCreate,
    response: Response,
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
) -> TaskOut:
    """提交异步任务。新建返回 202，幂等命中返回 200 且是同一个 task_id。"""
    task, created = services.submit_task(
        session,
        body,
        idempotency_key=idempotency_key,
        actor=actor(),
        request_id=request_id_var.get(),
    )
    if created:
        from app.workers.tasks import dispatch

        dispatch(task)
    response.status_code = 202 if created else 200
    return _task_out(session, task)


@router.get("/tasks/{task_id}", response_model=TaskOut)
def get_task(session: Db, task_id: str, project_id: str | None = None) -> TaskOut:
    task = services.get_task(session, task_id, project_id=project_id)
    if project_id is None:
        require_default_project(task.project_id)
    return _task_out(session, task)


@router.post("/tasks/{task_id}/approve", response_model=TaskOut)
def approve_task(session: Db, task_id: str, body: ApprovalCreate, project_id: str) -> TaskOut:
    """项目负责人批准正式执行。后端记录审批人与被批准的执行版本。

    写操作必须带项目上下文，归属不符返回 403 PROJECT_SCOPE_MISMATCH。
    """
    if get_settings().access_mode != "local":
        body = body.model_copy(update={"approver": actor()})
    task = services.approve_task(
        session,
        task_id,
        body,
        project_id=project_id,
        actor=actor(),
        request_id=request_id_var.get(),
    )
    from app.workers.tasks import dispatch

    dispatch(task)
    return _task_out(session, task)
