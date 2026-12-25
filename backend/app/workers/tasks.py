"""Celery dispatch, recovery and legacy probe execution."""

import logging

from sqlalchemy import or_, select

from app import plan_runs
from app.core.errors import ApprovalRequired
from app.db import get_sessionmaker
from app.models import AgentTask, ExecutionRun
from app.security.access import runner_can_claim, runner_project_ids
from app.services import assert_approved_for_execution, audit
from app.task_types import (
    FAILED,
    FINALIZING,
    QUEUED,
    RUNNING,
    SUCCEEDED,
    can_transition,
    resolve,
)
from app.workers import native_jobs, nodes, perf_cluster
from app.workers.celery_app import celery_app
from app.workers.perf_jobs import reconcile as reconcile_performance

logger = logging.getLogger("JayTestPilot.worker")


def enqueue_plan(session, body, key, *, actor, request_id):
    run, created = plan_runs.submit(session, body, key, actor=actor, request_id=request_id)
    if created:
        for task in plan_runs.advance(session, run.id):
            dispatch(task)
    return run.id, created


def dispatch(task: AgentTask, *, recover: bool = False) -> bool:
    """只投递已排队的任务。待审批任务不进队列。

    队列不可用不改变业务状态，也不让提交失败：任务留在 QUEUED，由 `redispatch_queued`
    重投。业务权威状态始终在 PostgreSQL（V1.0 §7.5、ADR-0021）。
    """
    if task.status != QUEUED and not recover:
        return False
    try:
        target = nodes.delivery_queue(task)
        options = {"queue": target} if target else {}
        run_task.apply_async(args=[task.id], task_id=f"run-{task.id}", retry=False, **options)
        return True
    except Exception as exc:  # noqa: BLE001 - 投递失败要可见但不致命
        logger.warning(
            "dispatch_unavailable",
            extra={"task_id": task.id, "error": type(exc).__name__},
        )
        return False


@celery_app.task(name="JayTestPilot.reconcile_execution")
def redispatch_queued(limit: int = 100) -> list[str]:
    """Recover database work even after a Redis delivery is lost."""

    if perf_cluster.is_worker():
        perf_cluster.reconcile()
        return []
    perf_cluster.reconcile(observer=True)
    if nodes.node_id() is None:
        reconcile_performance()
        native_jobs.reconcile()
    session = get_sessionmaker()()
    try:
        allowed_projects = runner_project_ids(session)
        plan_runs.recover(session, limit, allowed_projects=allowed_projects)
        cleanup = select(ExecutionRun.task_id).where(ExecutionRun.cleanup_status == "ERROR")
        tasks = session.scalars(
            select(AgentTask)
            .where(
                or_(
                    AgentTask.status == QUEUED,
                    or_(AgentTask.preflight_id.is_not(None), AgentTask.web_artifact_id.is_not(None),
                        AgentTask.task_type == "postman_plan_run")
                    & AgentTask.status.in_((RUNNING, FINALIZING)),
                    AgentTask.id.in_(cleanup),
                )
            )
            .where(AgentTask.project_id.in_(allowed_projects))
            .order_by(AgentTask.updated_at)
            .limit(limit)
        ).all()
        return [task.id for task in tasks if dispatch(task, recover=True)]
    finally:
        session.close()


def _advance(session, task: AgentTask, target: str, **fields) -> None:
    if not can_transition(task.status, target):
        logger.warning(
            "illegal_transition", extra={"task_id": task.id, "from": task.status, "to": target}
        )
        return
    task.status = target
    for key, value in fields.items():
        setattr(task, key, value)
    session.commit()


@celery_app.task(name="JayTestPilot.run_task", bind=True, max_retries=0)
def run_task(self, task_id: str) -> dict:  # noqa: ARG001 - bind 保留重试上下文
    session = get_sessionmaker()()
    try:
        task = session.get(AgentTask, task_id, with_for_update=True)
        if task is None:
            logger.error("task_missing", extra={"task_id": task_id})
            return {"task_id": task_id, "status": "NOT_FOUND"}
        if not runner_can_claim(session, task.project_id):
            logger.warning("worker_project_denied", extra={"task_id": task_id})
            return {"task_id": task_id, "status": "PROJECT_SCOPE_MISMATCH"}
        if task.preflight_id or task.web_artifact_id or task.task_type == "postman_plan_run":
            from app.workers.api_jobs import execute

            plan_run_id = task.plan_run_id
            session.close()
            result = execute(task_id)
            if plan_run_id is not None and result.get("status") != "PROJECT_SCOPE_MISMATCH":
                for next_task in plan_runs.advance(session, plan_run_id):
                    dispatch(next_task)
            return result
        if task.status != QUEUED:
            # 重复投递：按当前状态判断，不重复执行。
            logger.info("duplicate_delivery", extra={"task_id": task_id, "status": task.status})
            return {"task_id": task_id, "status": task.status, "duplicate": True}

        try:
            assert_approved_for_execution(session, task)
        except ApprovalRequired:
            _advance(session, task, FAILED, reason_code="APPROVAL_REQUIRED")
            return {"task_id": task_id, "status": task.status}

        task.attempt_count += 1
        _advance(session, task, RUNNING)

        spec = resolve(task.task_type)
        if not spec.executable_in_p1_02:
            _advance(session, task, FAILED, reason_code="EXECUTOR_NOT_AVAILABLE")
            audit(
                session,
                actor="worker",
                action="task.refuse",
                resource_type="task",
                resource_ref=task.id,
                project_id=task.project_id,
                reason_code="EXECUTOR_NOT_AVAILABLE",
            )
            session.commit()
            return {"task_id": task_id, "status": task.status, "reason_code": task.reason_code}

        # noop_probe：不访问任何业务目标，只收尾。
        _advance(session, task, FINALIZING)
        _advance(session, task, SUCCEEDED)
        logger.info("task_succeeded", extra={"task_id": task.id, "task_type": task.task_type})
        return {"task_id": task_id, "status": task.status}
    finally:
        session.close()
