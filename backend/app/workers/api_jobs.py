"""Durable execution and recovery for a signed API artifact."""

import json
import logging
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from hashlib import sha256 as hash_bytes

from docker.errors import DockerException, NotFound
from requests import RequestException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app import execution, services, web_assets
from app.core.errors import DomainError
from app.core.ids import new_id
from app.db import get_engine, get_sessionmaker, utcnow
from app.flow_compile import canonical, sha256
from app.models import (
    AgentTask,
    Environment,
    EvidenceArtifact,
    ExecutionAttachment,
    ExecutionRun,
    ExecutionStep,
    PreflightRun,
    RunnerNode,
    WebArtifact,
)
from app.security.access import runner_can_claim
from app.task_types import CANCELLED, FAILED, FINALIZING, QUEUED, RUNNING, SUCCEEDED, TIMEOUT
from app.workers import api_runner, native_jobs, nodes

logger = logging.getLogger("JayTestPilot.runner")
RUNNER_ERRORS = (DockerException, RequestException, OSError, DomainError)


@contextmanager
def _task_lease(task_id):
    # Session lock survives commits but is released on worker connection loss.
    params = {"task_id": task_id}
    with get_engine().connect() as connection:
        acquired = connection.scalar(
            text("SELECT pg_try_advisory_lock(hashtextextended(:task_id, 0))"), params
        )
        connection.commit()
        try:
            yield acquired
        finally:
            if acquired:
                try:
                    connection.execute(
                        text("SELECT pg_advisory_unlock(hashtextextended(:task_id, 0))"), params
                    )
                    connection.commit()
                except SQLAlchemyError:
                    connection.invalidate()


def execute(task_id: str) -> dict:
    with _task_lease(task_id) as acquired:
        if not acquired:
            return {"task_id": task_id, "duplicate": True}
        with get_sessionmaker()() as session:
            name = nodes.node_id()
            if name:
                existing = session.get(AgentTask, task_id)
                if existing is not None:
                    services.lock_project(session, existing.project_id)
            task = execution.lock_task(session, task_id)
            if not runner_can_claim(session, task.project_id):
                return {"task_id": task_id, "status": "PROJECT_SCOPE_MISMATCH"}
            run = execution.latest_run(session, task.id)
            if task.status == QUEUED:
                if name and not nodes.can_start(session, task, name):
                    return {"task_id": task_id, "status": QUEUED}
                task.status = RUNNING
                task.attempt_count += 1
                run = ExecutionRun(
                    id=new_id("run"),
                    task_id=task.id,
                    project_id=task.project_id,
                    attempt=task.attempt_count,
                    status=RUNNING,
                    runner_node_id=name,
                    deadline_at=utcnow() + timedelta(seconds=task.payload["timeout_seconds"]),
                )
                session.add(run)
            if run is not None and run.runner_node_id and run.runner_node_id != name:
                if task.status in {RUNNING, FINALIZING} and not nodes.live(session.get(RunnerNode, run.runner_node_id)):
                    run.cleanup_status = "ERROR"
                    run.status = FAILED
                    run.result_status = FAILED
                    run.reason_code = "RUNNER_LOST_RECONCILIATION_REQUIRED"
                    run.evidence_status = "PARTIAL" if run.launch_attempted else "NOT_STARTED"
                    run.finished_at = utcnow()
                    task.status, task.reason_code = FAILED, run.reason_code
                    session.commit()
                return {"task_id": task.id, "status": task.status, "reason_code": task.reason_code}
            session.commit()
            if task.status == RUNNING:
                _run_container(session, task, run)
            if run is not None and (task.status == FINALIZING or run.cleanup_status == "ERROR"):
                _finalize_cleanup(session, task, run)
            return {"task_id": task.id, "status": task.status, "reason_code": task.reason_code}


def _run_container(session, task, run):
    collection = task.task_type == "postman_plan_run"
    web = task.web_artifact_id is not None
    artifact = None if collection else (
        session.get(WebArtifact, task.web_artifact_id)
        if web
        else session.get(PreflightRun, task.preflight_id)
    )
    if not run.launch_attempted:
        session.refresh(task)
        if task.cancel_requested:
            _record(session, task, run, [], None, CANCELLED, "CANCELLED_BEFORE_START")
            return
        if utcnow() >= run.deadline_at:
            _record(session, task, run, [], None, TIMEOUT, "RUNNER_DEADLINE")
            return
        try:
            payload = execution.validate_launch(session, task)
        except DomainError as exc:
            _record(session, task, run, [], None, FAILED, exc.code)
            return
    try:
        client = api_runner.docker_client()
    except RUNNER_ERRORS as exc:
        logger.warning("runner_unavailable", extra={"run_id": run.id, "error": type(exc).__name__})
        _record(session, task, run, [], None, FAILED, "RUNNER_UNAVAILABLE")
        return
    try:
        container = api_runner.get_container(client, run.id)
        if not run.launch_attempted:
            if collection:
                if container is None:
                    container = native_jobs.create_runner(client, run.id, payload, label="jaytestpilot.execution_run")
            else:
                data = api_runner.payload(artifact, run.id)
                if container is None:
                    container = api_runner.create_container(client, run.id, artifact.ir["base_url"], web=web)
            # Linearize launch against project revision and environment changes.
            services.lock_project(session, task.project_id)
            task = execution.lock_task(session, task.id)
            if task.cancel_requested:
                _record(session, task, run, [], None, CANCELLED, "CANCELLED_BEFORE_START")
                return
            session.get(
                Environment, task.environment_id, with_for_update=True, populate_existing=True
            )
            try:
                payload = execution.validate_launch(session, task, lock=True)
                if collection:
                    native_jobs.bind_secrets(payload)
                    data = json.dumps(payload).encode() + b"\n"
            except ValueError:
                _record(session, task, run, [], None, FAILED, "COLLECTION_INPUT_INVALID")
                return
            except DomainError as exc:
                _record(session, task, run, [], None, FAILED, exc.code)
                return
            run.launch_attempted = True
            run.side_effects = "UNKNOWN"
            session.commit()
            api_runner.launch(container, data)
        elif container is None:
            _record(session, task, run, [], None, FAILED, "RUNNER_LOST_RECONCILIATION_REQUIRED")
            return
        elif container.status == "created":
            _record(
                session, task, run, [], None, FAILED, "LAUNCH_INTERRUPTED_RECONCILIATION_REQUIRED"
            )
            return

        final_status, reason = _watch(session, task, run, container)
        logs = container.logs(stdout=True, stderr=False, tail=350 if web else 200)
        if collection:
            exit_code = container.attrs["State"].get("ExitCode")
            rows = []
            if final_status is None:
                rows, final_status, reason = _collection_result(logs, exit_code)
            _record(session, task, run, rows, exit_code, final_status, reason)
            return
        rows = api_runner.step_summaries(logs, artifact.ir["steps"])
        exit_code = container.attrs["State"].get("ExitCode")
        if final_status is None:
            final_status, reason = _test_verdict(rows, exit_code, len(artifact.ir["steps"]))
        page_detail = None
        if web and artifact.kind == "SNAPSHOT" and final_status == SUCCEEDED:
            page_detail = web_assets.snapshot_evidence(logs, artifact)
            if page_detail is None:
                final_status, reason = FAILED, "EVIDENCE_INCOMPLETE"
        keep_attachments = web and (final_status == FAILED or artifact.ir.get("locator_check") is not None)
        attachments = api_runner.web_attachments(logs) if keep_attachments else {}
        _record(
            session,
            task,
            run,
            rows,
            exit_code,
            final_status,
            reason,
            attachments=attachments,
            page_detail=page_detail,
        )
    except RUNNER_ERRORS as exc:
        logger.warning(
            "runner_operation_failed", extra={"run_id": run.id, "error": type(exc).__name__}
        )
        reason = (
            "RUNNER_LOST_RECONCILIATION_REQUIRED" if run.launch_attempted else "RUNNER_START_FAILED"
        )
        _record(session, task, run, [], None, FAILED, reason)
    finally:
        client.close()


def _collection_result(logs, exit_code):
    if exit_code != 0 or not logs.startswith(b"JTP_RESULT "):
        return [], FAILED, "RUNNER_PROCESS_FAILED"
    try:
        result = json.loads(logs.removeprefix(b"JTP_RESULT "))
        if not 1 <= len(result["steps"]) == result["samples"] <= 200:
            raise ValueError
        rows = []
        for i, step in enumerate(result["steps"], 1):
            assertions = step["assertions"]
            passed = sum(a["passed"] is True for a in assertions)
            ok = bool(step["status"]) and passed == len(assertions)
            rows.append({
                "ordinal": i, "key": f"iteration-{int(step['iteration']) + 1}-request-{int(step['request']) + 1}",
                "method": "POSTMAN", "path": "", "http_status": int(step["status"]),
                "expected_status": None, "duration_ms": int(step["elapsed"]),
                "assertions_total": len(assertions), "assertions_passed": passed,
                "status": "PASSED" if ok else "FAILED", "reason_code": None if ok else "COLLECTION_FAILED",
            })
        if result["failed"] or any(r["status"] == "FAILED" for r in rows):
            return rows, FAILED, "COLLECTION_FAILED"
        return rows, SUCCEEDED, None
    except (ValueError, TypeError, KeyError, OverflowError):
        return [], FAILED, "EVIDENCE_INCOMPLETE"


def _watch(session, task, run, container):
    while True:
        container.reload()
        session.refresh(task, attribute_names=["cancel_requested"])
        if task.cancel_requested:
            status, reason = CANCELLED, "CANCELLED_BY_OPERATOR"
        elif container.status in {"exited", "dead"}:
            finished_at = datetime.fromisoformat(container.attrs["State"]["FinishedAt"])
            return (TIMEOUT, "RUNNER_DEADLINE") if finished_at > run.deadline_at else (None, None)
        elif utcnow() >= run.deadline_at:
            status, reason = TIMEOUT, "RUNNER_DEADLINE"
        else:
            time.sleep(0.15)
            continue
        if container.status == "running":
            container.kill()
            container.wait(timeout=5)
            container.reload()
        return status, reason


def _test_verdict(rows, exit_code, expected_steps):
    if (
        exit_code == 0
        and len(rows) == expected_steps
        and all(
            row["status"] == "PASSED"
            and row["http_status"] == row["expected_status"]
            and row["assertions_passed"] == row["assertions_total"]
            for row in rows
        )
    ):
        return SUCCEEDED, None
    if rows and rows[-1]["status"] == "FAILED" and rows[-1]["reason_code"]:
        code = rows[-1]["reason_code"]
        return (TIMEOUT if code == "REQUEST_TIMEOUT" else FAILED), code
    return FAILED, "EVIDENCE_INCOMPLETE" if exit_code == 0 else "RUNNER_PROCESS_FAILED"


def _record(
    session, task, run, rows, exit_code, status, reason, *, attachments=None, page_detail=None
):
    task = execution.lock_task(session, task.id)
    if task.cancel_requested and task.status == RUNNING:
        status = CANCELLED
        reason = "CANCELLED_BY_OPERATOR" if run.launch_attempted else "CANCELLED_BEFORE_START"
    if not run.launch_attempted:
        evidence_status = "NOT_STARTED"
    elif (
        rows
        and rows[-1]["status"] in {"PASSED", "FAILED"}
        and (status == SUCCEEDED or reason == "COLLECTION_FAILED" or (exit_code == 1 and rows[-1]["status"] == "FAILED"))
    ):
        evidence_status = "COMPLETE"
    else:
        evidence_status = "PARTIAL" if rows else "MISSING"
    if (
        reason in {"UI_ASSERTION_FAILED", "LOCATOR_STALE"}
        and set(attachments or {}) != api_runner.WEB_ATTACHMENTS.keys()
    ):
        evidence_status = "PARTIAL"
    try:
        if rows:
            with session.begin_nested():
                _store_evidence(session, run, rows, exit_code)
                for kind, data in (attachments or {}).items():
                    session.add(
                        ExecutionAttachment(
                            id=new_id("att"),
                            run_id=run.id,
                            kind=kind,
                            data=data,
                            sha256=hash_bytes(data).hexdigest(),
                        )
                    )
                if page_detail is not None:
                    session.get(WebArtifact, task.web_artifact_id).detail = page_detail
    except SQLAlchemyError as exc:
        logger.warning(
            "evidence_persistence_failed", extra={"run_id": run.id, "error": type(exc).__name__}
        )
        evidence_status = "WRITE_FAILED"
        if status == SUCCEEDED:
            status, reason = FAILED, "EVIDENCE_WRITE_FAILED"
    run.status = FINALIZING
    run.result_status = status
    run.reason_code = reason
    run.exit_code = exit_code
    run.evidence_status = evidence_status
    if status == SUCCEEDED and task.task_type != "web_snapshot":
        run.side_effects = "OBSERVED"
    task.status = FINALIZING
    session.commit()


def _store_evidence(session, run, rows, exit_code):
    for row in rows:
        session.add(
            ExecutionStep(id=new_id("step"), run_id=run.id, ordinal=row["ordinal"], summary=row)
        )
    content = {"exit_code": exit_code, "steps": rows}
    session.add(
        EvidenceArtifact(
            id=new_id("ev"),
            run_id=run.id,
            kind={"UI": "WEB_STEP_SUMMARY", "POSTMAN": "POSTMAN_STEP_SUMMARY"}.get(
                rows[0]["method"], "API_STEP_SUMMARY"
            ),
            content=content,
            sha256=sha256(canonical(content)),
        )
    )
    session.flush()


def _finalize_cleanup(session, task, run):
    try:
        with closing(api_runner.docker_client()) as client:
            container = api_runner.get_container(client, run.id)
            if container is not None:
                try:
                    container.remove(force=True)
                except NotFound:
                    pass
        run.cleanup_status = "CLEANED"
    except RUNNER_ERRORS as exc:
        run.cleanup_status = "ERROR"
        logger.warning(
            "runner_cleanup_failed", extra={"run_id": run.id, "error": type(exc).__name__}
        )
    if task.status == FINALIZING:
        run.status = run.result_status
        if run.cleanup_status == "ERROR" and run.status == SUCCEEDED:
            run.status, run.reason_code = FAILED, "RUNNER_CLEANUP_FAILED"
        task.status = run.status
        task.reason_code = run.reason_code
        run.finished_at = utcnow()
    session.commit()
