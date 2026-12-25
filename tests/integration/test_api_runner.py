"""P1-05 real API, PostgreSQL, Celery and Docker tests on the synthetic order service."""

import json
from contextlib import nullcontext
from datetime import datetime
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from docker.errors import DockerException
from sqlalchemy.exc import SQLAlchemyError

from app.flow_compile import canonical, sha256
from app.mcp.tools import tool_get_test_result
from app.workers import api_jobs
from app.workers.api_jobs import _test_verdict
from app.workers.api_runner import step_summaries
from app.workers.tasks import run_task
from tests.conftest import sut_a_url, wait_until
from tests.integration.test_flow_preflight import (
    _create,
    _preflight,
    _prepare,
    _project,
    _review,
)

RUNS = "/api/v1/test-runs"
TASKS = "/api/v1/tasks"


def approved_order(
    client, unique, *, delay_ms=0, fail_assertion=False, allow_writes=True, pause=False
):
    project, environment, draft = _prepare(client, unique)
    patched = client.patch(
        f"/api/v1/environments/{environment}",
        params={"project_id": project},
        json={
            "allow_dynamic_actions": allow_writes,
            "secret_refs": {"order": "env:JAYTESTPILOT_ORDER_TOKEN"},
        },
    )
    assert patched.status_code == 200, patched.text
    specs = client.get("/api/v1/api-specs", params={"project_id": project}).json()[
        "items"
    ]
    assets = client.get(
        "/api/v1/api-endpoints",
        params={"project_id": project, "api_spec_id": specs[0]["id"]},
    ).json()
    login = next(node["id"] for node in assets if node["operation_id"] == "login")
    for target in {row["operation_id"] for row in draft["steps"]}:
        link = client.post(
            "/api/v1/api-dependencies",
            json={
                "project_id": project,
                "source_endpoint_id": login,
                "target_endpoint_id": target,
                "dependency_type": "TOKEN",
                "mapping": {"header.Authorization": "$response.body#/access_token"},
            },
        )
        assert link.status_code == 201, link.text
        dependency = link.json()["id"]
        decision = client.post(
            f"/api/v1/api-dependencies/{dependency}/review",
            params={"project_id": project},
            json={"decision": "CONFIRMED"},
        )
        assert decision.status_code == 200, decision.text
        for row in draft["steps"]:
            if row["operation_id"] == target:
                row["inputs"]["header.Authorization"] = {
                    "source": "step",
                    "step": "login",
                    "pointer": "/access_token",
                    "dependency_id": dependency,
                    "scheme": "bearer",
                }
    if fail_assertion:
        draft["steps"][0]["assertions"][0]["equals"] = "CANCELLED"
    draft["steps"].insert(
        0,
        {
            "key": "login",
            "operation_id": login,
            "expected_status": 200,
            "inputs": {
                "header.Authorization": {
                    "source": "secret",
                    "name": "order",
                    "scheme": "bearer",
                },
                "query.delay_ms": {"source": "literal", "value": delay_ms},
            },
        },
    )
    flow = _create(client, draft)
    report = _preflight(client, project, environment, flow)
    assert report["status"] == "PASSED", report
    if pause:
        return project, report
    approval = _review(client, project, report)
    assert (
        approval.status_code == 200 and approval.json()["approval_status"] == "APPROVED"
    ), approval.text
    return {
        "project_id": project,
        "preflight_id": report["id"],
        "digest": report["digest"],
    }


def _start(client, data, key=None):
    return client.post(RUNS, json=data, headers={"Idempotency-Key": key or uuid4().hex})


def _task(client, task_id, project):
    response = client.get(f"{TASKS}/{task_id}", params={"project_id": project})
    assert response.status_code == 200
    return response.json()


def _result(client, task_id, project, terminal):
    def done():
        return _task(client, task_id, project)["status"] in {
            "SUCCEEDED",
            "FAILED",
            "CANCELLED",
            "TIMEOUT",
        }

    assert wait_until(done, timeout=45), _task(client, task_id, project)
    task = _task(client, task_id, project)
    data = client.get(
        f"{RUNS}/{task['run_ids'][-1]}", params={"project_id": project}
    ).json()
    assert task["status"] == terminal, data
    return data


def _count(run_id):
    out = httpx.get(f"{sut_a_url()}/_fixture/counts/{run_id}", trust_env=False)
    out.raise_for_status()
    return out.json()["requests"]


@pytest.mark.requires_worker
def test_approved_order_isolated_run_has_verifiable_redacted_evidence_and_no_duplicate(
    live_api, unique
):
    data = approved_order(live_api, unique, delay_ms=600)
    project = data["project_id"]
    key = uuid4().hex
    denied = _start(live_api, data | {"digest": "0" * 64})
    assert denied.status_code == 409
    started = _start(live_api, data, key)
    replay = _start(live_api, data, key)
    assert (started.status_code, replay.status_code) == (202, 200), (
        started.text,
        replay.text,
    )
    task_id = started.json()["task_id"]
    assert replay.json()["task_id"] == task_id
    review = live_api.get(
        f"/api/v1/preflight-runs/{data['preflight_id']}", params={"project_id": project}
    ).json()
    assert datetime.fromisoformat(
        started.json()["approval"]["approved_at"]
    ) == datetime.fromisoformat(review["decision"]["reviewed_at"])
    assert _start(live_api, data).status_code == 409
    run_task.apply_async(args=[task_id], retry=False)
    result = _result(live_api, task_id, project, "SUCCEEDED")
    assert (
        result["exit_code"],
        result["cleanup_status"],
        result["evidence_status"],
    ) == (0, "CLEANED", "COMPLETE")
    assert [step["http_status"] for step in result["steps"]] == [
        200,
        201,
        200,
        200,
        409,
        200,
        200,
    ]
    assert [step["assertions_passed"] for step in result["steps"]][-2:] == [1, 1]
    assert _count(result["run_id"]) == 7
    assert _task(live_api, task_id, project)["attempt_count"] == 1
    assert tool_get_test_result(project, result["run_id"]) == result
    evidence_url = f"{RUNS}/{result['run_id']}/evidence/{result['evidence']['id']}"
    evidence = live_api.get(evidence_url, params={"project_id": project}).json()
    assert sha256(canonical(evidence["content"])) == evidence["sha256"]
    assert "access_token" not in json.dumps(
        evidence
    ) and "Authorization" not in json.dumps(evidence)
    assert (
        live_api.get(
            evidence_url, params={"project_id": _project(live_api, unique)}
        ).status_code
        == 403
    )


@pytest.mark.requires_worker
def test_started_run_cancels_and_cannot_retry_unknown_side_effects(live_api, unique):
    data = approved_order(live_api, unique, delay_ms=7000)
    started = _start(live_api, data)
    assert started.status_code == 202, started.text
    task_id = started.json()["task_id"]
    project = data["project_id"]

    def login_started():
        task = _task(live_api, task_id, project)
        return (
            task["status"] == "RUNNING"
            and bool(task["run_ids"])
            and _count(task["run_ids"][0]) > 0
        )

    assert wait_until(login_started, timeout=12), _task(live_api, task_id, project)
    assert (
        live_api.post(
            f"{TASKS}/{task_id}/cancel", params={"project_id": project}
        ).status_code
        == 200
    )
    result = _result(live_api, task_id, project, "CANCELLED")
    assert result["cleanup_status"] == "CLEANED" and result["side_effects"] == "UNKNOWN"
    assert _count(result["run_id"]) == 1
    assert (
        live_api.post(
            f"{TASKS}/{task_id}/retry", params={"project_id": project}
        ).status_code
        == 409
    )


@pytest.mark.requires_worker
def test_timeout_and_business_failure_have_distinct_results(live_api, unique):
    timeout_data = approved_order(live_api, unique, delay_ms=6000)
    started = _start(live_api, timeout_data | {"timeout_seconds": 2})
    assert started.status_code == 202, started.text
    timeout = _result(
        live_api, started.json()["task_id"], timeout_data["project_id"], "TIMEOUT"
    )
    assert (
        timeout["reason_code"] == "RUNNER_DEADLINE"
        and timeout["cleanup_status"] == "CLEANED"
    )
    failed_data = approved_order(live_api, unique, fail_assertion=True)
    start_failed = _start(live_api, failed_data)
    assert start_failed.status_code == 202, start_failed.text
    failed = _result(
        live_api, start_failed.json()["task_id"], failed_data["project_id"], "FAILED"
    )
    assert (
        failed["reason_code"] == "JSON_ASSERTION_FAILED"
        and failed["evidence_status"] == "COMPLETE"
    )
    assert failed["steps"][-1]["http_status"] == 201


def test_approval_with_writes_disabled_does_not_enqueue(live_api, unique):
    data = approved_order(live_api, unique, allow_writes=False)
    denied = _start(live_api, data)
    assert (
        denied.status_code == 409
        and denied.json()["error"]["code"] == "APPROVAL_REQUIRED"
    )


def test_evidence_filters_extra_fields_and_rejects_success_without_complete_steps():
    steps = [
        {
            "key": "safe",
            "method": "GET",
            "path": "/orders/{id}",
            "expected_status": 200,
            "assertions": [{"pointer": "/id", "equals": "fixture"}],
        }
    ]
    event = b'JTP_STEP {"ordinal":1,"status":"PASSED","http_status":200,"assertions_passed":0,"extra":"synthetic-clear-text"}'
    evidence = step_summaries(event, steps)
    assert len(evidence) == 1 and "synthetic-clear-text" not in json.dumps(evidence)
    assert _test_verdict(evidence, 0, 1) == ("FAILED", "EVIDENCE_INCOMPLETE")
    assert _test_verdict([], 0, 1) == ("FAILED", "EVIDENCE_INCOMPLETE")


def test_evidence_and_cleanup_failures_remain_visible(monkeypatch):
    task = SimpleNamespace(id="task_fixture", status="RUNNING", cancel_requested=False)
    run = SimpleNamespace(id="run_fixture", launch_attempted=True)
    session = SimpleNamespace(begin_nested=nullcontext, commit=lambda: None)

    def evidence_error(*args):
        raise SQLAlchemyError("synthetic evidence write failure")

    monkeypatch.setattr(api_jobs.execution, "lock_task", lambda *_: task)
    monkeypatch.setattr(api_jobs, "_store_evidence", evidence_error)
    api_jobs._record(session, task, run, [{"status": "PASSED"}], 0, "SUCCEEDED", None)
    assert (run.result_status, run.evidence_status, run.reason_code) == (
        "FAILED",
        "WRITE_FAILED",
        "EVIDENCE_WRITE_FAILED",
    )

    def cleanup_error(*args, **kwargs):
        raise DockerException("synthetic cleanup failure")

    # A successful test whose container cannot be removed must also fail visibly.
    task.status = "FINALIZING"
    run.result_status, run.reason_code = "SUCCEEDED", None
    monkeypatch.setattr(
        api_jobs.api_runner,
        "docker_client",
        lambda: SimpleNamespace(close=lambda: None),
    )
    monkeypatch.setattr(
        api_jobs.api_runner,
        "get_container",
        lambda *_: SimpleNamespace(remove=cleanup_error),
    )
    api_jobs._finalize_cleanup(session, task, run)
    assert (task.status, run.cleanup_status, run.reason_code) == (
        "FAILED",
        "ERROR",
        "RUNNER_CLEANUP_FAILED",
    )
    monkeypatch.setattr(api_jobs.api_runner, "get_container", lambda *_: None)
    api_jobs._finalize_cleanup(session, task, run)
    assert run.cleanup_status == "CLEANED" and task.status == "FAILED"


def test_agent_checkpoint_and_project_search(client, unique):
    project, report = approved_order(client, unique, pause=True)
    other = _project(client, unique)

    def search(scope, keyword):
        response = client.get("/api/v1/agent/assets", params={"project_id": scope, "q": keyword})
        assert response.status_code == 200, response.text
        return response.json()

    assert search(other, report["id"]) == []
    assert search(project, "%") == []
    rows = search(project, "")
    assert any(row["id"] == report["environment_snapshot_id"] for row in rows)
    assert all(set(row) == {"kind", "label", "id", "parent", "created_at"} for row in rows)
    assert search(project, report["id"])[0]["kind"] == "预检"
    assert _review(client, project, report).json()["approval_status"] == "APPROVED"
    body = {"project_id": project, "preflight_id": report["id"], "digest": report["digest"]}
    key = "agent-" + report["id"]
    task = _start(client, body, key).json()["task_id"]
    assert _start(client, body, key).json()["task_id"] == task
    assert [r["id"] for r in search(project, report["id"]) if r["kind"] == "任务"] == [task]
    assert search(other, task) == []
