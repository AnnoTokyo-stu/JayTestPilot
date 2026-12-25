"""领域服务。REST 与 MCP 适配层都只调用这里，不复制业务逻辑。"""

import hashlib
import json

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import (
    ApprovalRequired,
    Conflict,
    IdempotencyConflict,
    NotFound,
    ProjectScopeMismatch,
    ValidationFailed,
)
from app.core.ids import new_id
from app.db import utcnow
from app.models import (
    DEFAULT_ORGANIZATION_ID,
    AgentTask,
    AuditLog,
    Environment,
    EnvironmentSnapshot,
    Project,
    TaskApproval,
)
from app.schemas import (
    ApprovalCreate,
    EnvironmentCreate,
    EnvironmentUpdate,
    ProjectCreate,
    TaskCreate,
)
from app.security import scope, secrets
from app.task_types import PENDING_REVIEW, QUEUED, resolve

# 这些字段变化后，已有审批失效、需要重新预检与审批（ADR-0020）。
REAPPROVAL_FIELDS = ("base_url", "allowed_hosts", "allow_dynamic_actions", "variables", "secret_refs", "enabled")


def audit(
    session: Session,
    *,
    actor: str,
    action: str,
    resource_type: str,
    resource_ref: str,
    project_id: str | None = None,
    request_id: str | None = None,
    **details: object,
) -> None:
    session.add(
        AuditLog(
            id=new_id("aud"),
            project_id=project_id,
            actor=actor,
            action=action,
            resource_type=resource_type,
            resource_ref=resource_ref,
            request_id=request_id,
            details=secrets.redact(details),
            created_at=utcnow(),
        )
    )


# --- 项目 ---


def list_projects(
    session: Session, page: int, page_size: int, *, project_ids: tuple[str, ...] | None = None,
    organization_id: str | None = DEFAULT_ORGANIZATION_ID,
) -> tuple[list[Project], int]:
    query = select(Project)
    count = select(func.count()).select_from(Project)
    if organization_id is not None:
        owned = Project.organization_id == organization_id
        query, count = query.where(owned), count.where(owned)
    if project_ids is not None:
        allowed = Project.id.in_(project_ids)
        query, count = query.where(allowed), count.where(allowed)
    total = session.scalar(count) or 0
    rows = session.scalars(query.order_by(Project.created_at).offset((page - 1) * page_size).limit(page_size)).all()
    return list(rows), total


def get_project(session: Session, project_id: str) -> Project:
    project = session.get(Project, project_id)
    if project is None:
        raise NotFound("project not found", project_id=project_id)
    return project


def lock_project(session: Session, project_id: str) -> None:
    if session.get(Project, project_id, with_for_update=True) is None:
        raise NotFound("project not found", project_id=project_id)


def create_project(session: Session, data: ProjectCreate, *, actor: str, request_id: str | None) -> Project:
    organization_id = data.organization_id or DEFAULT_ORGANIZATION_ID
    project = Project(
        id=new_id("proj"), name=data.name, description=data.description, organization_id=organization_id,
    )
    session.add(project)
    audit(
        session,
        actor=actor,
        action="project.create",
        resource_type="project",
        resource_ref=project.id,
        project_id=project.id,
        request_id=request_id,
        name=data.name,
        organization_id=organization_id,
    )
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if exc.orig.diag.constraint_name == "uq_projects_organization_name":
            raise Conflict("project name already exists in this organization", name=data.name) from None
        raise
    return project


# --- 环境 ---


def list_environments(
    session: Session, project_id: str, page: int, page_size: int
) -> tuple[list[Environment], int]:
    get_project(session, project_id)
    where = Environment.project_id == project_id
    total = session.scalar(select(func.count()).select_from(Environment).where(where)) or 0
    rows = session.scalars(
        select(Environment)
        .where(where)
        .order_by(Environment.created_at)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return list(rows), total


def get_environment(session: Session, environment_id: str, *, project_id: str | None = None) -> Environment:
    environment = session.get(Environment, environment_id)
    if environment is None:
        raise NotFound("environment not found", environment_id=environment_id)
    if project_id is not None:
        scope.assert_environment_in_project(environment, project_id)
    return environment


def create_environment(
    session: Session, project_id: str, data: EnvironmentCreate, *, actor: str, request_id: str | None
) -> Environment:
    get_project(session, project_id)
    if session.scalar(
        select(Environment).where(
            Environment.project_id == project_id, Environment.name == data.name
        )
    ):
        raise Conflict("environment name already exists in project", name=data.name)

    allowed_hosts = sorted({scope.host_of(data.base_url), *(h for h in data.allowed_hosts)})
    environment = Environment(
        id=new_id("env"),
        project_id=project_id,
        name=data.name,
        base_url=data.base_url,
        allowed_hosts=allowed_hosts,
        variables=secrets.reject_plaintext_in_variables(data.variables),
        secret_refs=secrets.validate_secret_refs(data.secret_refs),
        allow_dynamic_actions=data.allow_dynamic_actions,
        enabled=data.enabled,
        version=1,
    )
    session.add(environment)
    audit(
        session,
        actor=actor,
        action="environment.create",
        resource_type="environment",
        resource_ref=environment.id,
        project_id=project_id,
        request_id=request_id,
        name=data.name,
        allowed_hosts=allowed_hosts,
        allow_dynamic_actions=data.allow_dynamic_actions,
    )
    session.commit()
    return environment


def update_environment(
    session: Session,
    environment_id: str,
    data: EnvironmentUpdate,
    *,
    project_id: str,
    actor: str,
    request_id: str | None,
) -> Environment:
    """按项目上下文更新环境。归属不符时在任何写入前拒绝，资源状态不变。"""
    environment = get_environment(session, environment_id, project_id=project_id)
    changes = data.model_dump(exclude_unset=True)
    if "variables" in changes:
        changes["variables"] = secrets.reject_plaintext_in_variables(changes["variables"])
    if "secret_refs" in changes:
        changes["secret_refs"] = secrets.validate_secret_refs(changes["secret_refs"])
    if "base_url" in changes or "allowed_hosts" in changes:
        base_url = changes.get("base_url", environment.base_url)
        hosts = changes.get("allowed_hosts", environment.allowed_hosts)
        changes["allowed_hosts"] = sorted({scope.host_of(base_url), *hosts})

    bumps_version = any(field in changes and getattr(environment, field) != changes[field]
                        for field in REAPPROVAL_FIELDS)
    for field, value in changes.items():
        setattr(environment, field, value)
    if bumps_version:
        environment.version += 1

    audit(
        session,
        actor=actor,
        action="environment.update",
        resource_type="environment",
        resource_ref=environment.id,
        project_id=environment.project_id,
        request_id=request_id,
        changed_fields=sorted(changes),
        version=environment.version,
        requires_reapproval=bumps_version,
    )
    session.commit()
    return environment


# --- 任务 ---


def fingerprint(data: TaskCreate) -> str:
    canonical = json.dumps(
        {
            "project_id": data.project_id,
            "environment_id": data.environment_id,
            "task_type": data.task_type,
            "payload": data.payload,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def snapshot_environment(session: Session, environment: Environment) -> EnvironmentSnapshot:
    snapshot = EnvironmentSnapshot(
        id=new_id("envsnap"),
        project_id=environment.project_id,
        environment_id=environment.id,
        environment_version=environment.version,
        base_url=environment.base_url,
        allowed_hosts=list(environment.allowed_hosts),
        variables=dict(environment.variables),
        secret_refs=dict(environment.secret_refs),
        allow_dynamic_actions=environment.allow_dynamic_actions,
        created_at=utcnow(),
    )
    session.add(snapshot)
    return snapshot


def _find_by_idempotency_key(
    session: Session, *, project_id: str, task_type: str, idempotency_key: str
) -> AgentTask | None:
    return session.scalar(
        select(AgentTask).where(
            AgentTask.project_id == project_id,
            AgentTask.task_type == task_type,
            AgentTask.idempotency_key == idempotency_key,
        )
    )


def submit_task(
    session: Session,
    data: TaskCreate,
    *,
    idempotency_key: str,
    actor: str,
    request_id: str | None,
) -> tuple[AgentTask, bool]:
    """提交异步任务。返回 (任务, 是否新建)。

    同一幂等键 + 同一请求内容返回同一 task_id；请求内容不同抛 IdempotencyConflict。
    并发提交由 uq_agent_tasks_idempotency 唯一约束裁决：只有一个事务提交成功，
    其余事务整体回滚，因此不会重复创建任务、环境快照和审计记录。
    """
    if not idempotency_key.strip():
        raise ValidationFailed("Idempotency-Key header is required")

    task_type = resolve(data.task_type)
    digest = fingerprint(data)
    lookup = {
        "project_id": data.project_id,
        "task_type": data.task_type,
        "idempotency_key": idempotency_key,
    }

    existing = _find_by_idempotency_key(session, **lookup)
    if existing is not None:
        return _replay(existing, digest, idempotency_key), False

    get_project(session, data.project_id)
    environment = get_environment(session, data.environment_id, project_id=data.project_id)
    scope.assert_environment_usable(environment)

    targets = data.payload.get("targets", [])
    if not isinstance(targets, list):
        raise ValidationFailed("payload.targets must be a list of absolute URLs")
    scope.assert_targets_allowed(targets, environment)
    scope.assert_dynamic_actions_allowed(bool(data.payload.get("dynamic_actions")), environment)

    snapshot = snapshot_environment(session, environment)
    # 先落快照，保证 agent_tasks 的外键在同一事务内已可引用。
    session.flush()
    task = AgentTask(
        id=new_id("task"),
        project_id=data.project_id,
        environment_id=environment.id,
        environment_snapshot_id=snapshot.id,
        task_type=data.task_type,
        status=PENDING_REVIEW if task_type.requires_approval else QUEUED,
        idempotency_key=idempotency_key,
        request_fingerprint=digest,
        payload=data.payload,
        requires_approval=task_type.requires_approval,
    )
    session.add(task)
    audit(
        session,
        actor=actor,
        action="task.submit",
        resource_type="task",
        resource_ref=task.id,
        project_id=task.project_id,
        request_id=request_id,
        task_type=task.task_type,
        status=task.status,
        idempotency_key=idempotency_key,
    )
    try:
        session.commit()
    except IntegrityError:
        # 并发下的输家：回滚连带丢弃本事务的快照与审计，再按赢家的记录作答。
        session.rollback()
        winner = _find_by_idempotency_key(session, **lookup)
        if winner is None:
            raise
        return _replay(winner, digest, idempotency_key), False
    return task, True


def _replay(existing: AgentTask, digest: str, idempotency_key: str) -> AgentTask:
    """幂等命中。请求内容不同则拒绝，不改写已有任务。"""
    if existing.request_fingerprint != digest:
        raise IdempotencyConflict(
            "idempotency key was already used with a different request body",
            task_id=existing.id,
            idempotency_key=idempotency_key,
        )
    return existing


def get_task(session: Session, task_id: str, *, project_id: str | None = None) -> AgentTask:
    task = session.get(AgentTask, task_id)
    if task is None:
        raise NotFound("task not found", task_id=task_id)
    if project_id is not None and task.project_id != project_id:
        raise ProjectScopeMismatch(
            "task does not belong to the given project", project_id=project_id, task_id=task_id
        )
    return task


def list_tasks(
    session: Session,
    *,
    project_id: str | None,
    status: str | None,
    task_type: str | None,
    page: int,
    page_size: int,
    project_ids: tuple[str, ...] | None = None,
) -> tuple[list[AgentTask], int]:
    filters = []
    if project_ids is not None:
        filters.append(AgentTask.project_id.in_(project_ids))
    if project_id:
        filters.append(AgentTask.project_id == project_id)
    elif project_ids is None:
        filters.append(AgentTask.project_id.in_(
            select(Project.id).where(Project.organization_id == DEFAULT_ORGANIZATION_ID)
        ))
    if status:
        filters.append(AgentTask.status == status)
    if task_type:
        filters.append(AgentTask.task_type == task_type)
    total = session.scalar(select(func.count()).select_from(AgentTask).where(*filters)) or 0
    rows = session.scalars(
        select(AgentTask)
        .where(*filters)
        .order_by(AgentTask.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return list(rows), total


def get_approval(session: Session, task_id: str) -> TaskApproval | None:
    return session.scalar(select(TaskApproval).where(TaskApproval.task_id == task_id))


def approve_task(
    session: Session,
    task_id: str,
    data: ApprovalCreate,
    *,
    project_id: str,
    actor: str,
    request_id: str | None,
) -> AgentTask:
    """项目负责人批准正式执行。记录审批人与被批准的执行版本。

    归属不符时在任何写入前拒绝，任务状态与审批记录都不变。
    """
    task = get_task(session, task_id, project_id=project_id)
    if not task.requires_approval:
        raise Conflict("task type does not require approval", task_id=task_id)
    if task.status != PENDING_REVIEW:
        raise Conflict("task is not waiting for approval", task_id=task_id, status=task.status)
    if get_approval(session, task_id) is not None:
        raise Conflict("task is already approved", task_id=task_id)

    session.add(
        TaskApproval(
            id=new_id("appr"),
            project_id=task.project_id,
            task_id=task.id,
            approver=data.approver,
            approved_execution_version=data.approved_execution_version,
            note=data.note,
            approved_at=utcnow(),
        )
    )
    task.status = QUEUED
    audit(
        session,
        actor=actor,
        action="task.approve",
        resource_type="task",
        resource_ref=task.id,
        project_id=task.project_id,
        request_id=request_id,
        approver=data.approver,
        approved_execution_version=data.approved_execution_version,
    )
    session.commit()
    return task


def assert_approved_for_execution(session: Session, task: AgentTask) -> None:
    if task.requires_approval and get_approval(session, task.id) is None:
        raise ApprovalRequired("formal execution requires an approval record", task_id=task.id)
