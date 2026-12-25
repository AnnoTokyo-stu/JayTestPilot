"""Exercise durable plan stages with real approved artifacts."""

from types import SimpleNamespace
from uuid import uuid4

import pytest

from app import plan_runs
from app.core.errors import ValidationFailed
from tests.conftest import wait_until
from tests.integration.test_api_runner import _count
from tests.integration.test_plan_runs import (
    RUNS,
    _body,
    _collection,
    _done,
    _expect,
    _order,
    _plan,
    _report,
    _submit,
    _suite,
)


def workflow(client, unique, *, failed=False, delay=0):
    project, api, binding = _order(client, unique, delay_ms=delay)
    env = api["environment_id"]
    left, a = _collection(client, project, env, title="left", csv="input\nleft\n")
    right, b = _collection(client, project, env, title="right", expected=404 if failed else 200,
                           csv="input\nright\n")
    check, c = _collection(client, project, env, title="joined")
    suite = _suite(client, project, "staged", left, right, check, api)
    plan = _plan(client, project, "barrier", suite)
    body = _body(project, plan, a, b, c, binding)
    body["stages"] = [{"width": 2}, {"when": "SUCCESS"}, {"when": "FAILURE"}]
    return body


@pytest.mark.requires_worker
def test_failure_compensates_once(live_api, unique):
    body = workflow(live_api, unique, failed=True)
    key = uuid4().hex
    rid = _submit(live_api, body, key=key)["task_id"]
    assert _submit(live_api, body, key=key, code=200)["task_id"] == rid
    _submit(live_api, {**body, "stages": None}, key=key, code=409)
    report = _done(live_api, body["project_id"], rid, "FAILED")
    left, right, skipped, compensation = report["items"]
    assert [i["status"] for i in report["items"]] == ["SUCCEEDED", "FAILED", "SKIPPED", "SUCCEEDED"]
    assert left["data_sha256"] != right["data_sha256"] and not skipped["attempts"]
    assert right["reason_code"] == "COLLECTION_FAILED"
    (action,) = compensation["attempts"]
    assert _count(action["run_id"]) == 7
    assert max(t["attempts"][0]["finished_at"] for t in (left, right)) <= action["started_at"]
    assert _submit(live_api, body, key=key, code=200)["items"] == report["items"]


@pytest.mark.requires_worker
def test_iteration_barriers(live_api, unique):
    body = workflow(live_api, unique)
    body["stages"][0]["repeat"] = 2
    rid = _submit(live_api, body)["task_id"]
    report = _done(live_api, body["project_id"], rid, "SUCCEEDED")
    items = report["items"]
    assert [(i["stage"], i["iteration"], i["branch"]) for i in items] == [
        (1, 1, 1), (1, 1, 2), (1, 2, 1), (1, 2, 2), (2, 1, 1), (3, 1, 1)]
    assert items[-1]["status"] == "SKIPPED" and not items[-1]["attempts"]
    runs = [i["attempts"][0] for i in items[:-1]]
    assert len({r["run_id"] for r in runs}) == len({r["evidence"]["id"] for r in runs}) == 5
    assert max(r["finished_at"] for r in runs[:2]) <= min(r["started_at"] for r in runs[2:])
    assert max(r["finished_at"] for r in runs[2:4]) <= runs[4]["started_at"]
    import os
    if os.getenv("CHECK_OVERLAP"):
        assert max(r["started_at"] for r in runs[:2]) < min(r["finished_at"] for r in runs[:2])


@pytest.mark.requires_worker
def test_cancel_group(live_api, unique):
    body = workflow(live_api, unique)
    rid = _submit(live_api, body)["task_id"]
    pid = body["project_id"]
    assert wait_until(lambda: any(i["status"] == "RUNNING" for i in _report(live_api, pid, rid)["items"][:2]))
    _expect(live_api.post(f"{RUNS}/{rid}/cancel", params={"project_id": pid}), 200)
    items = _done(live_api, pid, rid, "CANCELLED")["items"]
    assert all(i["status"] in ("SUCCEEDED", "CANCELLED") for i in items[:2])
    assert all(not i["attempts"] and i["status"] == "SKIPPED" for i in items[2:])


def test_retry_only_unlaunched_branch(monkeypatch):
    run = SimpleNamespace(cancel_requested=False, manifest={
        "stages": [plan_runs.Stage(width=2).model_dump(), plan_runs.Stage().model_dump()],
        "max_attempts": 2,
    })
    left = SimpleNamespace(status="SUCCEEDED")
    right = SimpleNamespace(id="right", status="FAILED", attempt_count=1, reason_code="RUNNER_UNAVAILABLE")
    next_item = SimpleNamespace(status="WAITING")
    tasks = [left, right, next_item]
    attempt = SimpleNamespace(launch_attempted=False, cleanup_status="CLEANED", reason_code=right.reason_code)
    audited = []
    monkeypatch.setattr(plan_runs.execution, "latest_run", lambda session, key: {"right": attempt}[key])
    monkeypatch.setattr(plan_runs.execution, "validate_launch", lambda session, task: None)
    monkeypatch.setattr(plan_runs.execution, "_audit_task", lambda session, task, *args: audited.append(task.id))
    assert plan_runs._advance_stages(None, run, tasks) == [right]
    assert [task.status for task in tasks] == ["SUCCEEDED", "QUEUED", "WAITING"]
    assert plan_runs._advance_stages(None, run, tasks) == []
    assert audited == ["right"]
    right.status = "SUCCEEDED"
    assert plan_runs._advance_stages(None, run, tasks) == [next_item]


def test_stage_limits():
    from pydantic import ValidationError

    for invalid in ({"repeat": 0}, {"repeat": 6}, {"width": 5}, {"width": True}):
        with pytest.raises(ValidationError):
            plan_runs.Stage(**invalid)
    read = ({"kind": "POSTMAN"}, None)
    write = ({"kind": "API"}, None)
    for stages, approvals in [
        ([{"width": 2}], [read]), ([{"repeat": 2}], [write]), ([{"width": 2}], [read, write]),
        ([{"width": 4, "repeat": 5}, {"repeat": 5}], [read] * 5),
        ([{}, {"when": "FAILURE", "repeat": 2}], [read, read]),
    ]:
        with pytest.raises(ValidationFailed):
            plan_runs._expand([plan_runs.Stage(**s) for s in stages], approvals)


@pytest.mark.requires_worker
def test_redelivery_during_staged_write(live_api, unique):
    from app.workers.tasks import run_task

    project, item, binding = _order(live_api, unique, delay_ms=7000)
    read, follow = _collection(live_api, project, item["environment_id"])
    suite = _suite(live_api, project, "checkpoint", item, read)
    body = _body(project, suite, binding, follow, kind="SUITE")
    body["stages"] = [{}, {"when": "SUCCESS"}]
    key = uuid4().hex
    rid = _submit(live_api, body, key=key)["task_id"]

    def active():
        first = _report(live_api, project, rid)["items"][0]
        return first["attempts"] and _count(first["attempts"][0]["run_id"]) == 1

    assert wait_until(active)
    head = _report(live_api, project, rid)["items"][0]
    original = head["attempts"][0]["run_id"]
    print("CHECKPOINT_ACTIVE", rid, original, flush=True)
    run_task.apply_async(args=[head["task_id"]], retry=False)
    assert _submit(live_api, body, key=key, code=200)["task_id"] == rid
    final = _done(live_api, project, rid, "SUCCEEDED")
    first, second = final["items"]
    assert len(first["attempts"]) == len(second["attempts"]) == 1
    assert first["attempts"][0]["run_id"] == original
    assert first["attempts"][0]["finished_at"] <= second["attempts"][0]["started_at"]
    assert _count(original) == 7
    print("CHECKPOINT_RESTORED", rid, original, _count(original), flush=True)
