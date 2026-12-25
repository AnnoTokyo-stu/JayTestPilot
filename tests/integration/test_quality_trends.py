from datetime import datetime, timedelta

import pytest

from app.core.ids import new_id
from app.db import get_sessionmaker, utcnow
from app.evaluation_rules import DATASETS
from app.models import (
    AgentTask,
    ApiBusinessFlow,
    EnvironmentSnapshot,
    ExecutionRun,
    ExecutionStep,
    PreflightRun,
)
from app.quality_trends import REPORT_ZONE
from tests.integration.test_api_runner import _result
from tests.integration.test_evaluation import payload
from tests.integration.test_flow_preflight import _project
from tests.integration.test_web_assets import (
    PRD,
    V1,
    _case_review,
    _environment,
    _expect,
    _import,
    _make_script,
    _review_script,
    _snapshot,
    _submit,
)

ROOT = f"{V1}/quality-trends"
pytestmark = pytest.mark.requires_db


def prepare_snapshot(session, project, env):
    item = EnvironmentSnapshot(
        id=new_id("envs"), project_id=project, environment_id=env, environment_version=1,
        base_url="http://ui-sut:3000", allowed_hosts=["ui-sut"], variables={}, secret_refs={},
        allow_dynamic_actions=True, created_at=utcnow(),
    )
    session.add(item)
    session.flush()
    return item.id


def fixture_flow(session, project):
    flow = ApiBusinessFlow(id=new_id("flow"), project_id=project, name="质量趋势对账",
                           revision=1, steps=[], fixtures={})
    session.add(flow)
    session.flush()
    return flow.id


def terminal(session, project, env, snapshot, completed, status, *, channel="api", count=1,
             reason=None, flow=None):
    proof = None
    if flow:
        proof = PreflightRun(
            id=new_id("pre"), project_id=project, flow_id=flow, environment_id=env,
            environment_snapshot_id=snapshot, mode="STATIC", status="SUCCEEDED", issues=[],
            script_sha256="a" * 64, expires_at=completed,
        )
        session.add(proof)
        session.flush()
    task = AgentTask(
        id=new_id("task"), project_id=project, environment_id=env,
        environment_snapshot_id=snapshot, task_type="web_case_run" if channel == "web"
        else "api_business_flow_run", status=status, idempotency_key=new_id("fixture"),
        request_fingerprint="a" * 64, payload={"digest": "b" * 64},
        attempt_count=count, created_at=completed - timedelta(minutes=10), updated_at=completed,
        reason_code=reason, preflight_id=proof.id if proof else None,
    )
    session.add(task)
    session.flush()
    run = None
    for attempt in range(1, count + 1):
        done = completed - timedelta(minutes=count - attempt)
        run = ExecutionRun(
            id=new_id("run"), project_id=project, task_id=task.id, attempt=attempt,
            status=status if attempt == count else "FAILED", deadline_at=done,
            finished_at=done, created_at=done - timedelta(seconds=5), updated_at=done, reason_code=reason,
        )
        session.add(run)
    session.flush()
    if status == "FAILED" and run:
        session.add(ExecutionStep(id=new_id("step"), run_id=run.id, ordinal=1,
                                  summary={"status": "FAILED", "key": "fixture_assertion"}))
    return run.id if run else task.id


def test_rollup_latest_attempt_date_boundary_and_project_scope(client, unique):
    project = _project(client, unique)
    other = _project(client, unique)
    env = _environment(client, project)
    other_env = _environment(client, other)
    midnight = datetime(2026, 11, 6, tzinfo=REPORT_ZONE)
    with get_sessionmaker()() as session:
        snapshot = prepare_snapshot(session, project, env)
        outside = prepare_snapshot(session, other, other_env)
        flow = fixture_flow(session, project)
        terminal(session, project, env, snapshot, midnight - timedelta(seconds=1), "FAILED")
        success = terminal(session, project, env, snapshot, midnight, "SUCCEEDED", count=2, flow=flow)
        terminal(session, project, env, snapshot, midnight + timedelta(minutes=1), "SUCCEEDED")
        failed = terminal(session, project, env, snapshot, midnight + timedelta(minutes=2), "FAILED",
                          reason="CHECK_FAILED", channel="web")
        timeout = terminal(session, project, env, snapshot, midnight + timedelta(minutes=3),
                           "TIMEOUT", reason="TIMEOUT", flow=flow)
        terminal(session, project, env, snapshot, midnight + timedelta(minutes=4), "CANCELLED", count=0)
        terminal(session, project, env, snapshot, midnight + timedelta(days=2), "FAILED")
        terminal(session, other, other_env, outside, midnight, "SUCCEEDED")
        session.commit()
    params = {"project_id": project, "start": "2026-11-06", "end": "2026-11-07"}
    report = _expect(client.get(ROOT, params=params), 200)
    assert report["total"] == {
        "total": 5, "passed": 2, "failed": 1, "timeout": 1, "cancelled": 1,
        "retries": 1, "eligible": 4, "pass_rate": 0.5,
    }
    assert report["periods"][1]["pass_rate"] is None
    assert report["periods"][0]["coverage"] is None and report["periods"][1]["coverage"] is None
    assert report["coverage"]["snapshots"] == []
    assert report["stability"]["comparable"] == report["stability"]["inconsistent"] == 1
    assert report["stability"]["examples"][0]["examples"] == {"SUCCEEDED": success, "TIMEOUT": timeout}
    assert _expect(client.get(ROOT, params={**params, "channel": "web"}), 200)["total"]["total"] == 1
    assert _expect(client.get(ROOT, params={**params, "project_id": other}), 200)["total"]["total"] == 1
    details = _expect(client.get(f"{ROOT}/failures", params={**params, "reason": "CHECK_FAILED"}), 200)
    assert [(row["run_id"], row["step"]) for row in details["items"]] == [(failed, "fixture_assertion")]
    weekly = _expect(client.get(ROOT, params={**params, "grain": "week", "end": "2026-11-10"}), 200)
    assert [(row["start"], row["end"]) for row in weekly["periods"]] == [
        ("2026-11-06", "2026-11-08"), ("2026-11-09", "2026-11-10"),
    ]
    assert client.get(ROOT, params={**params, "start": "2026-11-08"}).status_code == 400


def capture_coverage(client, project, env):
    scope = {"project_id": project}
    doc = _import(client, project, "趋势验收购物车", "md", PRD)
    item = doc["requirements"][0]
    case = item["cases"][0]
    before = _expect(client.post(f"{ROOT}/coverage-snapshots", params=scope), 201)
    assert before["summary"]["reviewed"] == 0
    _expect(client.post(f"{V1}/requirements/{item['id']}/review",
                        params=scope, json={}), 200)
    _case_review(client, scope, case, "APPROVED")
    reviewed = _expect(client.post(f"{ROOT}/coverage-snapshots", params=scope), 201)
    assert reviewed["summary"]["covered"] == 1 and reviewed["summary"]["script_ready"] == 0
    page = _snapshot(client, project, env)
    script = _make_script(client, project, page, case)
    _review_script(client, scope, script)
    approved = _expect(client.post(f"{ROOT}/coverage-snapshots", params=scope), 201)
    assert approved["summary"]["script_ready"] == 1
    assert _expect(client.post(f"{ROOT}/coverage-snapshots", params=scope), 201)["id"] == approved["id"]
    task = _submit(client, scope, script, new_id("quality"))
    run = _result(client, task["task_id"], project, "SUCCEEDED")
    assert run["steps"][-1]["key"] == "cart" and run["steps"][-1]["assertions_passed"] == 1
    after = _expect(client.post(f"{ROOT}/coverage-snapshots", params=scope), 201)
    assert after["summary"]["execution_passed"] == 1
    return {"before": before, "reviewed": reviewed, "approved": approved, "after": after,
            "script": script, "requirement": item["id"], "passed_run": run["run_id"]}


@pytest.mark.requires_worker
def test_coverage_snapshots_use_real_review_and_runner(live_api, unique):
    project = _project(live_api, unique)
    coverage = capture_coverage(live_api, project, _environment(live_api, project))
    params = {"project_id": project}
    path = f"{ROOT}/coverage-snapshots/{coverage['before']['id']}"
    snapshot = _expect(live_api.get(path, params=params), 200)
    assert snapshot["summary"]["reviewed"] == 0
    assert snapshot["requirements"][0]["requirement_id"] == coverage["requirement"]
    assert live_api.get(path, params={"project_id": _project(live_api, unique)}).status_code == 404


def test_quality_comparison_uses_common_samples_only(client, unique):
    project = _project(client, unique)
    scope = {"project_id": project}
    prior = _expect(client.post(f"{V1}/agent-evaluations", params=scope, json=payload(DATASETS[0], "first")), 201)
    updated = payload(DATASETS[1], "next")
    next(sample for sample in updated["samples"] if sample["key"] == "diagnosis.1")["observations"]["step"] = "bad"
    record = _expect(client.post(f"{V1}/agent-evaluations", params=scope, json=updated), 201)
    day = utcnow().astimezone(REPORT_ZONE).date().isoformat()
    output = _expect(client.get(ROOT, params={**scope, "start": day, "end": day}), 200)
    second = next(item for item in output["evaluations"] if item["id"] == record["id"])
    assert second["baseline_id"] == prior["id"]
    assert (second["comparable"], second["passed"], second["regressed"]) == (18, 17, 1)
    assert output["model_cost"] is None
