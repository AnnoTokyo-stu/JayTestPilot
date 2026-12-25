"""Persist and advance serial or staged execution over individually approved artifacts."""

from collections import Counter
from typing import Literal

from pydantic import Field, model_validator
from sqlalchemy import select

from app import execution, services, test_plans, web_assets
from app.core.errors import Conflict, DomainError, IdempotencyConflict, ValidationFailed
from app.core.ids import new_id
from app.db import utcnow
from app.flow_compile import canonical, sha256
from app.models import AgentTask, EnvironmentSnapshot, PlanRun, TestPlan, TestSuite
from app.schemas import AssetText
from app.task_types import CANCELLED, FAILED, FINALIZING, QUEUED, RUNNING, SUCCEEDED, TERMINAL

WAITING = "WAITING"
SKIPPED = "SKIPPED"
ACTIVE = (QUEUED, RUNNING)
ACTIVE_ITEM = {QUEUED, RUNNING, FINALIZING}


class ApprovalBinding(test_plans.StrictModel):
    artifact_id: AssetText
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class Stage(test_plans.StrictModel):
    width: int = Field(default=1, ge=1, le=4, strict=True)
    repeat: int = Field(default=1, ge=1, le=5, strict=True)
    when: Literal["ALWAYS", "SUCCESS", "FAILURE"] = "ALWAYS"


def _expand(stages, approvals):
    if sum(s.width for s in stages) != len(approvals):
        raise ValidationFailed("Stages must cover each original position exactly once")
    if sum(s.width * s.repeat for s in stages) > test_plans.MAX_ITEMS:
        raise ValidationFailed("Expanded workflow exceeds the plan limit")
    offset = 0
    expanded = []
    for index, stage in enumerate(stages, 1):
        group = approvals[offset:offset + stage.width]
        if index == 1 and stage.when != "ALWAYS":
            raise ValidationFailed("First stage must be unconditional")
        if stage.when == "FAILURE" and (index != len(stages) or stage.width != 1 or stage.repeat != 1):
            raise ValidationFailed("Compensation must be a single final position")
        if (stage.repeat > 1 or stage.width > 1) and any(e["kind"] != "POSTMAN" for e, _ in group):
            raise ValidationFailed("Only approved read-only collections can repeat or fan out")
        for iteration in range(1, stage.repeat + 1):
            for branch, (entry, decision) in enumerate(group, 1):
                expanded.append(({
                    **entry, "stage": index, "iteration": iteration, "branch": branch,
                    "source_position": offset + branch, "when": stage.when,
                }, decision))
        offset += stage.width
    return expanded


class RunCreate(test_plans.StrictModel):
    project_id: AssetText
    source_kind: Literal["SINGLE", "SUITE", "PLAN"]
    source_id: AssetText | None = None
    item: test_plans.SuiteItem | None = None
    stages: list[Stage] | None = Field(default=None, min_length=1, max_length=test_plans.MAX_ITEMS)
    bindings: list[ApprovalBinding] = Field(min_length=1, max_length=test_plans.MAX_ITEMS)

    @model_validator(mode="after")
    def validate_source(self):
        if self.source_kind == "SINGLE":
            if self.source_id is not None or self.item is None:
                raise ValueError("single execution requires an item and no source_id")
        elif self.source_id is None or self.item is not None:
            raise ValueError("suite and plan executions require a source_id and no single item")
        return self


def _manifest_source(session, body):
    source = {"kind": body.source_kind, "id": body.source_id}
    if body.source_kind == "SINGLE":
        return source, [body.item.model_dump()], "STOP", execution.MAX_ATTEMPTS
    if body.source_kind == "SUITE":
        suite = test_plans.scoped(session.get(TestSuite, body.source_id), body.project_id)
        source.update(name=suite.name, revision=suite.revision)
        return source, suite.items, "STOP", execution.MAX_ATTEMPTS
    plan = test_plans.scoped(session.get(TestPlan, body.source_id), body.project_id)
    suites = test_plans.suites_for_plan(session, body.project_id, plan.suite_ids)
    source.update(name=plan.name, revision=plan.revision, suite_ids=plan.suite_ids)
    items = [{**item, "suite_id": suite.id} for suite in suites for item in suite.items]
    return source, items, plan.failure_policy, plan.max_attempts


def _approved_entry(session, project_id, item, binding):
    if item["kind"] == "POSTMAN":
        from app.plan_collections import approved_entry

        return approved_entry(session, project_id, item, binding)
    asset = test_plans.item_asset(session, project_id, item)
    is_api = item["kind"] == "API"
    if is_api:
        artifact, snapshot, decision = execution.approved_artifact(
            session, project_id, binding.artifact_id, binding.digest
        )
        version_id = artifact.flow_id
        task_column = AgentTask.preflight_id
    else:
        artifact = web_assets.get_asset(session, project_id, binding.artifact_id, "TEST")
        decision = web_assets.validate_task(session, project_id, artifact.id, binding.digest)
        snapshot = session.get(EnvironmentSnapshot, artifact.environment_snapshot_id)
        version_id = artifact.case_version_id
        task_column = AgentTask.web_artifact_id
    if version_id != item["version_id"] or artifact.environment_id != item["environment_id"]:
        raise ValidationFailed("approval does not match the selected version and environment")
    if session.scalar(select(AgentTask.id).where(task_column == artifact.id)):
        raise Conflict("execution approval has already been used", artifact_id=artifact.id)
    entry = {
        **item,
        "name": asset.name if is_api else asset.title,
        "revision": asset.revision,
        "artifact_id": artifact.id,
        "approval_digest": binding.digest,
        "script_sha256": artifact.script_sha256,
        "environment_snapshot_id": snapshot.id,
        "environment_version": snapshot.environment_version,
    }
    if is_api and artifact.fixture_bindings:
        entry["fixture_bindings"] = artifact.fixture_bindings
    return entry, decision


def submit(session, body: RunCreate, key, *, actor, request_id):
    if not key.strip() or len(key) > 200:
        raise ValidationFailed("Idempotency-Key must contain 1 to 200 characters")
    services.lock_project(session, body.project_id)
    fields = body.model_dump(exclude={"stages"} if body.stages is None else set())
    fingerprint = sha256(canonical(fields))
    previous = session.scalar(
        select(PlanRun).where(
            PlanRun.project_id == body.project_id,
            PlanRun.idempotency_key == key,
        )
    )
    if previous is not None:
        if previous.request_fingerprint != fingerprint:
            raise IdempotencyConflict("idempotency key was already used with a different plan run")
        # Report reads lock children, while the Worker may insert a Run under a child lock.
        session.commit()
        return previous, False
    source, items, policy, max_attempts = _manifest_source(session, body)
    if len(items) != len(body.bindings):
        raise ValidationFailed("provide one approval binding per item in execution order")
    if len({binding.artifact_id for binding in body.bindings}) != len(items):
        raise ValidationFailed("an approval artifact can be bound to only one execution item")
    approvals = [
        _approved_entry(session, body.project_id, item, binding)
        for item, binding in zip(items, body.bindings, strict=True)
    ]
    if body.stages:
        approvals = _expand(body.stages, approvals)
    manifest = {
        **({"stages": fields["stages"]} if body.stages else {}),
        "source": source,
        "failure_policy": policy,
        "max_attempts": max_attempts,
        "items": [entry for entry, _ in approvals],
    }
    run = PlanRun(
        id=new_id("planrun"),
        project_id=body.project_id,
        idempotency_key=key,
        request_fingerprint=fingerprint,
        manifest=manifest,
        manifest_sha256=sha256(canonical(manifest)),
        status=QUEUED,
    )
    session.add(run)
    session.flush()
    for position, (entry, decision) in enumerate(approvals, 1):
        ref, task_type = {
            "API": ("preflight_id", execution.TASK_TYPE),
            "WEB": ("web_artifact_id", "web_case_run"),
            "POSTMAN": ("collection_id", "postman_plan_run"),
        }[entry["kind"]]
        artifact = {ref: entry["artifact_id"]}
        payload = {
            **artifact,
            "digest": entry["approval_digest"],
            "timeout_seconds": entry["timeout_seconds"],
        }
        task = AgentTask(
            id=new_id("task"),
            project_id=run.project_id,
            environment_id=entry["environment_id"],
            environment_snapshot_id=entry["environment_snapshot_id"],
            plan_run_id=run.id,
            plan_position=position,
            task_type=task_type,
            status=WAITING,
            requires_approval=True,
            idempotency_key=f"{run.id}:{position}",
            request_fingerprint=sha256(canonical(payload)),
            payload=payload,
            **({} if ref == "collection_id" else artifact),
        )
        execution.persist_task(session, task, decision, actor, request_id, "plan_run.reserve_item")
    _audit(session, run, actor, request_id, "plan_run.submit")
    session.commit()
    return run, True


def _audit(session, run, actor, request_id, action):
    services.audit(
        session,
        actor=actor,
        request_id=request_id,
        action=action,
        resource_type="plan_run",
        resource_ref=run.id,
        project_id=run.project_id,
        manifest_sha256=run.manifest_sha256,
    )


def _tasks(session, run, *, read=False):
    return list(
        session.scalars(
            select(AgentTask)
            .where(AgentTask.plan_run_id == run.id)
            .order_by(AgentTask.plan_position)
            .with_for_update(read=read)
            .execution_options(populate_existing=True)
        )
    )


def _finish(run, tasks, status, reason):
    run.status, run.reason_code, run.finished_at = status, reason, utcnow()
    for task in tasks:
        if task.status == WAITING:
            task.status, task.reason_code = SKIPPED, reason


def _cancel(run, tasks):
    for current in tasks:
        if current.status == QUEUED:
            current.cancel_requested = True
            current.status, current.reason_code = CANCELLED, "CANCELLED_BEFORE_START"
        elif current.status == RUNNING:
            current.cancel_requested = True
    if not any(t.status in ACTIVE_ITEM for t in tasks):
        _finish(run, tasks, CANCELLED, "PLAN_CANCELLED")


def _resume_item(session, run, task, attempt):
    if not execution.retryable(task, attempt, max_attempts=run.manifest["max_attempts"]):
        return False
    try:
        execution.validate_launch(session, task)
    except DomainError as exc:
        task.reason_code = exc.code
        return False
    task.status, task.reason_code = QUEUED, None
    execution._audit_task(session, task, "worker", None, "plan_run.retry_item")
    return True


def _advance_locked(session, run, tasks):
    if run.cancel_requested:
        _cancel(run, tasks)
        return None
    if any(task.status in ACTIVE_ITEM for task in tasks):
        return None
    last_finished = next((task for task in reversed(tasks) if task.status in TERMINAL), None)
    failed = []
    for task in tasks:
        if task.status == WAITING:
            task.status = QUEUED
            run.status = RUNNING
            return task
        if task.status not in TERMINAL:
            return None
        if task.status == SUCCEEDED:
            continue
        attempt = execution.latest_run(session, task.id)
        if task is last_finished and _resume_item(session, run, task, attempt):
            return task
        if attempt is not None and attempt.cleanup_status == "ERROR":
            _finish(run, tasks, FAILED, "PLAN_ITEM_CLEANUP_FAILED")
            return None
        if run.manifest["failure_policy"] == "STOP":
            _finish(run, tasks, task.status, "PLAN_STOPPED_AFTER_ITEM")
            return None
        failed.append(task)
    if failed:
        _finish(run, tasks, failed[0].status, "PLAN_COMPLETED_WITH_FAILURES")
    else:
        _finish(run, tasks, SUCCEEDED, None)
    return None


def _advance_stages(session, run, tasks):
    """Reconstruct each barrier from durable positions under the parent row lock."""
    if run.cancel_requested:
        _cancel(run, tasks)
        return []
    if any(task.status in ACTIVE_ITEM for task in tasks):
        return []
    failure = None
    offset = 0
    for stage in run.manifest["stages"]:
        for _ in range(stage["repeat"]):
            group = tasks[offset:offset + stage["width"]]
            offset += stage["width"]
            if all(t.status == SKIPPED for t in group):
                continue
            if all(t.status == WAITING for t in group):
                eligible = (stage["when"] == "FAILURE" if failure else stage["when"] != "FAILURE")
                if failure and stage["when"] == "ALWAYS" and run.manifest["failure_policy"] == "CONTINUE":
                    eligible = True
                if not eligible:
                    for task in group:
                        task.status, task.reason_code = SKIPPED, "CONDITION_NOT_MET"
                    continue
                for task in group:
                    task.status = QUEUED
                run.status = RUNNING
                return group
            retry = []
            for task in group:
                if task.status == SUCCEEDED:
                    continue
                attempt = execution.latest_run(session, task.id)
                if attempt is not None and attempt.cleanup_status == "ERROR":
                    _finish(run, tasks, FAILED, "PLAN_ITEM_CLEANUP_FAILED")
                    return []
                if task.reason_code and "RECONCILIATION_REQUIRED" in task.reason_code:
                    _finish(run, tasks, FAILED, task.reason_code)
                    return []
                if execution.retryable(task, attempt, max_attempts=run.manifest["max_attempts"]):
                    retry.append((task, attempt))
                failure = failure or task.status
            ready = []
            if all(t.status == WAITING for t in tasks[offset:]):
                ready = [t for t, a in retry if _resume_item(session, run, t, a)]
            if ready:
                return ready
    _finish(run, tasks, failure or SUCCEEDED, "PLAN_COMPLETED_WITH_FAILURES" if failure else None)
    return []


def advance(session, run_id):
    run = session.get(PlanRun, run_id, with_for_update=True, populate_existing=True)
    ready = []
    if run is not None and run.status in ACTIVE:
        tasks = _tasks(session, run)
        if "stages" in run.manifest:
            ready = _advance_stages(session, run, tasks)
        elif task := _advance_locked(session, run, tasks):
            ready.append(task)
    session.commit()
    return ready


def recover(session, limit, *, allowed_projects):
    run_ids = list(
        session.scalars(
            select(PlanRun.id)
            .where(PlanRun.status.in_(ACTIVE), PlanRun.project_id.in_(allowed_projects))
            .order_by(PlanRun.updated_at, PlanRun.id)
            .limit(limit)
        )
    )
    for run_id in run_ids:
        advance(session, run_id)


def cancel(session, project_id, run_id, *, actor, request_id):
    run = test_plans.scoped(
        session.get(PlanRun, run_id, with_for_update=True, populate_existing=True), project_id
    )
    if run.cancel_requested:
        return
    if run.status not in ACTIVE:
        raise Conflict("plan run is already terminal")
    run.cancel_requested = True
    _cancel(run, _tasks(session, run))
    _audit(session, run, actor, request_id, "plan_run.cancel")
    session.commit()


def report(session, project_id, run_id):
    run = test_plans.scoped(
        session.get(PlanRun, run_id, with_for_update={"read": True}, populate_existing=True),
        project_id,
    )
    items, counts = [], Counter()
    for entry, task in zip(run.manifest["items"], _tasks(session, run, read=True), strict=True):
        attempts = [
            execution.get_result(session, project_id, rid)
            for rid in execution.run_ids(session, task.id)
        ]
        counts[task.status] += 1
        items.append(
            {
                **entry,
                "position": task.plan_position,
                "task_id": task.id,
                "status": task.status,
                "reason_code": task.reason_code,
                "attempts": attempts,
            }
        )
    attempts = [attempt for item in items for attempt in item["attempts"]]
    return {
        "task_id": run.id,
        "project_id": project_id,
        "status": run.status,
        "reason_code": run.reason_code,
        "cancel_requested": run.cancel_requested,
        "source": run.manifest["source"],
        **({"stages": run.manifest["stages"]} if "stages" in run.manifest else {}),
        "manifest_sha256": run.manifest_sha256,
        "failure_policy": run.manifest["failure_policy"],
        "max_attempts": run.manifest["max_attempts"],
        "created_at": run.created_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "summary": {
            "items": len(items),
            "item_statuses": dict(counts),
            "attempts": len(attempts),
            "steps": sum(len(attempt["steps"]) for attempt in attempts),
            "evidence": sum(
                int(attempt["evidence"] is not None) + len(attempt.get("attachments", []))
                for attempt in attempts
            ),
        },
        "items": items,
    }
