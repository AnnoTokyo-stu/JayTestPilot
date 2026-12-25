"""Submission and scoped projections for approved API executions."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import flow_services, services
from app.core.errors import (
    ApprovalRequired,
    Conflict,
    IdempotencyConflict,
    NotFound,
    ProjectScopeMismatch,
    ValidationFailed,
)
from app.core.ids import new_id
from app.flow_compile import render_script
from app.flow_contract import TestIR
from app.models import (
    AgentTask,
    DocumentRequirement,
    EnvironmentSnapshot,
    EvidenceArtifact,
    ExecutionAttachment,
    ExecutionRun,
    ExecutionStep,
    PreflightRun,
    TaskApproval,
    TestCaseVersion,
    WebArtifact,
)
from app.schemas import AssetText, TaskCreate
from app.security import targets
from app.task_types import CANCELLED, FAILED, FINALIZING, QUEUED, TERMINAL

TASK_TYPE = "api_business_flow_run"
MAX_ATTEMPTS = 2
ORDER_SECRET_REF = "env:JAYTESTPILOT_ORDER_TOKEN"


class ExecutionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: AssetText
    preflight_id: AssetText
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    timeout_seconds: int = Field(default=60, ge=1, le=300)


def _preflight(session, project_id, preflight_id):
    run = session.get(PreflightRun, preflight_id)
    if run is None:
        raise NotFound("preflight not found")
    if run.project_id != project_id:
        raise ProjectScopeMismatch("preflight does not belong to project", project_id=project_id)
    return run


def approved_artifact(session: Session, project_id: str, preflight_id: str, digest: str):
    run = _preflight(session, project_id, preflight_id)
    report = flow_services.get_preflight(session, project_id, preflight_id)
    if report.approval_status != "APPROVED" or report.digest != digest:
        raise ApprovalRequired(
            "execution requires a current approval of this exact preflight digest"
        )
    ir = TestIR.model_validate(run.ir)
    snapshot = session.get(EnvironmentSnapshot, run.environment_snapshot_id)
    targets.authorize(snapshot, "api", units=len(ir.steps),
                      writes=any(step.method not in {"GET", "HEAD", "OPTIONS"} for step in ir.steps))
    if ir.base_url != snapshot.base_url.rstrip("/"):
        raise ValidationFailed(
            "Runner target differs from the approved snapshot"
        )
    if (
        any(step.method not in {"GET", "HEAD", "OPTIONS"} for step in ir.steps)
        and not snapshot.allow_dynamic_actions
    ):
        raise ApprovalRequired("the approved environment does not allow business writes")
    for step in ir.steps:
        for binding in step.inputs.values():
            if binding.source == "secret" and binding.ref != ORDER_SECRET_REF:
                raise ValidationFailed(
                    "Runner does not support the requested synthetic Secret reference"
                )
    if render_script(ir) != run.script:
        raise Conflict("script template changed; generate and approve fresh preflight evidence")
    return run, snapshot, report.decision


def submit_execution(
    session: Session, data: ExecutionCreate, *, key: str, actor: str, request_id: str | None
):
    if not key.strip() or len(key) > 200:
        raise ValidationFailed("Idempotency-Key must contain 1 to 200 characters")
    services.lock_project(session, data.project_id)
    run = _preflight(session, data.project_id, data.preflight_id)
    payload = {
        "digest": data.digest,
        "preflight_id": data.preflight_id,
        "timeout_seconds": data.timeout_seconds,
    }
    fingerprint = services.fingerprint(
        TaskCreate(
            project_id=data.project_id,
            environment_id=run.environment_id,
            task_type=TASK_TYPE,
            payload=payload,
        )
    )
    existing = session.scalar(
        select(AgentTask).where(
            AgentTask.project_id == data.project_id,
            AgentTask.task_type == TASK_TYPE,
            AgentTask.idempotency_key == key,
        )
    )
    if existing is not None:
        if existing.request_fingerprint != fingerprint or existing.preflight_id != run.id:
            raise IdempotencyConflict(
                "idempotency key was already used with a different request", task_id=existing.id
            )
        return existing, False
    if session.scalar(select(AgentTask.id).where(AgentTask.preflight_id == run.id)):
        raise Conflict("an execution task already exists for this approval")
    _, snapshot, decision = approved_artifact(session, data.project_id, run.id, data.digest)
    task = AgentTask(
        id=new_id("task"),
        project_id=data.project_id,
        environment_id=run.environment_id,
        environment_snapshot_id=snapshot.id,
        preflight_id=run.id,
        task_type=TASK_TYPE,
        status=QUEUED,
        idempotency_key=key,
        request_fingerprint=fingerprint,
        payload=payload,
        requires_approval=True,
    )
    persist_task(session, task, decision, actor, request_id, "execution.submit")
    session.commit()
    return task, True


def persist_task(session, task, decision, actor, request_id, action):
    session.add(task)
    session.flush()
    if decision is not None:
        session.add(
            TaskApproval(
                id=new_id("appr"),
                project_id=task.project_id,
                task_id=task.id,
                approver=decision["reviewer"],
                approved_execution_version=task.payload["digest"],
                approved_at=datetime.fromisoformat(decision["reviewed_at"]),
            )
        )
    _audit_task(session, task, actor, request_id, action)


def _audit_task(session, task, actor, request_id, action):
    services.audit(
        session,
        actor=actor,
        action=action,
        resource_type="task",
        resource_ref=task.id,
        project_id=task.project_id,
        request_id=request_id,
        preflight_id=task.preflight_id,
        **({"web_artifact_id": task.web_artifact_id} if task.web_artifact_id else {}),
        **({"plan_run_id": task.plan_run_id, "position": task.plan_position} if task.plan_run_id else {}),
    )


def lock_task(session: Session, task_id: str):
    return session.get(AgentTask, task_id, with_for_update=True, populate_existing=True)


def _execution_task(session, project_id, task_id):
    task = lock_task(session, task_id)
    if task is None or (not task.preflight_id and not task.web_artifact_id
                        and task.task_type != "postman_plan_run"):
        raise NotFound("approved execution task not found")
    if task.project_id != project_id:
        raise ProjectScopeMismatch("task does not belong to project", project_id=project_id)
    if task.plan_run_id:
        raise Conflict("this execution is managed by its plan run", plan_run_id=task.plan_run_id)
    return task


def latest_run(session: Session, task_id: str):
    return session.scalar(
        select(ExecutionRun)
        .where(ExecutionRun.task_id == task_id)
        .order_by(ExecutionRun.attempt.desc())
        .limit(1)
    )


def cancel_task(
    session: Session, project_id: str, task_id: str, *, actor: str, request_id: str | None
):
    task = _execution_task(session, project_id, task_id)
    if task.cancel_requested or task.status == CANCELLED:
        return task
    if task.status in TERMINAL or task.status == FINALIZING:
        raise Conflict("execution is already finishing or terminal")
    task.cancel_requested = True
    if task.status == QUEUED:
        task.status = CANCELLED
        task.reason_code = "CANCELLED_BEFORE_START"
    _audit_task(session, task, actor, request_id, "execution.cancel")
    session.commit()
    return task


def retry_task(
    session: Session, project_id: str, task_id: str, *, actor: str, request_id: str | None
):
    task = _execution_task(session, project_id, task_id)
    run = latest_run(session, task.id)
    if not retryable(task, run):
        raise Conflict("retry requires a confirmed pre-launch failure and a remaining attempt")
    validate_launch(session, task)
    task.status = QUEUED
    task.reason_code = None
    _audit_task(session, task, actor, request_id, "execution.retry")
    session.commit()
    return task


def retryable(task, run, *, max_attempts=MAX_ATTEMPTS):
    return (
        task.status == FAILED
        and task.attempt_count < max_attempts
        and run is not None
        and not run.launch_attempted
        and run.cleanup_status == "CLEANED"
        and run.reason_code in {"RUNNER_UNAVAILABLE", "RUNNER_START_FAILED"}
    )


def validate_launch(session, task, *, lock=False):
    if task.task_type == "postman_plan_run":
        from app.plan_collections import validate_task

        return validate_task(session, task, lock=lock)
    if task.web_artifact_id:
        from app.web_assets import validate_task

        validate_task(session, task.project_id, task.web_artifact_id, task.payload["digest"])
    else:
        approved_artifact(session, task.project_id, task.preflight_id, task.payload["digest"])


def run_ids(session: Session, task_id: str) -> list[str]:
    return list(
        session.scalars(
            select(ExecutionRun.id)
            .where(ExecutionRun.task_id == task_id)
            .order_by(ExecutionRun.attempt)
        )
    )


def _scoped_run(session: Session, project_id: str, run_id: str) -> ExecutionRun:
    run = session.get(ExecutionRun, run_id)
    if run is None:
        raise NotFound("execution run not found")
    if run.project_id != project_id:
        raise ProjectScopeMismatch(
            "execution run does not belong to project", project_id=project_id
        )
    return run


def get_result(session: Session, project_id: str, run_id: str) -> dict:
    run = _scoped_run(session, project_id, run_id)
    task = session.get(AgentTask, run.task_id)
    evidence = session.scalar(select(EvidenceArtifact).where(EvidenceArtifact.run_id == run.id))
    steps = session.scalars(
        select(ExecutionStep).where(ExecutionStep.run_id == run.id).order_by(ExecutionStep.ordinal)
    )
    result = {
        "run_id": run.id,
        "project_id": project_id,
        "task_id": task.id,
        "attempt": run.attempt,
        "runner_node_id": run.runner_node_id,
        "preflight_id": task.preflight_id,
        "environment_snapshot_id": task.environment_snapshot_id,
        "approval_digest": task.payload["digest"],
        "status": run.status,
        "reason_code": run.reason_code,
        "exit_code": run.exit_code,
        "evidence_status": run.evidence_status,
        "cleanup_status": run.cleanup_status,
        "side_effects": run.side_effects,
        "started_at": run.created_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "steps": [{"step_id": step.id, **step.summary} for step in steps],
        "evidence": None
        if evidence is None
        else {"id": evidence.id, "kind": evidence.kind, "sha256": evidence.sha256},
    }
    if task.preflight_id:
        preflight = session.get(PreflightRun, task.preflight_id)
        if preflight.fixture_bindings:
            result["fixture_bindings"] = preflight.fixture_bindings
    if task.web_artifact_id:
        artifact = session.get(WebArtifact, task.web_artifact_id)
        result["web_artifact_id"] = artifact.id
        result["script_sha256"] = artifact.script_sha256
        result["page_snapshot_id"] = artifact.page_snapshot_id
        if artifact.ir.get("locator_repair"):
            result["locator_repair"] = artifact.ir["locator_repair"]
        if artifact.case_version_id:
            case = session.get(TestCaseVersion, artifact.case_version_id)
            requirement = session.get(DocumentRequirement, case.requirement_id)
            result.update(
                case_version_id=case.id,
                case_revision=case.revision,
                requirement_id=requirement.id,
                document_id=requirement.document_id,
                source_location=case.source_location,
            )
        result["attachments"] = [
            {"id": row.id, "kind": row.kind, "sha256": row.sha256}
            for row in session.execute(
                select(ExecutionAttachment.id, ExecutionAttachment.kind, ExecutionAttachment.sha256)
                .where(ExecutionAttachment.run_id == run.id)
                .order_by(ExecutionAttachment.kind)
            )
        ]
    return result


def get_evidence(session: Session, project_id: str, run_id: str, evidence_id: str) -> dict:
    _scoped_run(session, project_id, run_id)
    evidence = session.get(EvidenceArtifact, evidence_id)
    if evidence is None or evidence.run_id != run_id:
        raise NotFound("run evidence not found")
    return {
        "id": evidence.id,
        "run_id": run_id,
        "kind": evidence.kind,
        "sha256": evidence.sha256,
        "content": evidence.content,
    }
