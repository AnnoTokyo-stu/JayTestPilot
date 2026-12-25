"""Exercise serial API/Web work through the real Compose Worker and shared Runner."""

from datetime import datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from app import plan_runs
from app.core.errors import ApprovalRequired, IdempotencyConflict, ProjectScopeMismatch
from app.core.ids import new_id
from app.db import get_sessionmaker, utcnow
from app.mcp.tools import (
    tool_create_test_plan,
    tool_create_test_suite,
    tool_get_plan_run,
    tool_start_plan_run,
)
from app.models import AgentTask, ExecutionRun
from app.workers.tasks import redispatch_queued, run_task
from tests.conftest import wait_until
from tests.integration.test_api_runner import _count, approved_order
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
)

SUITES = f"{V1}/test-suites"
PLANS = f"{V1}/test-plans"
RUNS = f"{V1}/plan-runs"
FINAL = {"SUCCEEDED", "FAILED", "TIMEOUT", "CANCELLED"}


def _order(client, unique, **options):
    approval = approved_order(client, unique, **options)
    project = approval["project_id"]
    proof = _expect(
        client.get(
            f"{V1}/preflight-runs/{approval['preflight_id']}", params={"project_id": project}
        ),
        200,
    )
    item = {
        "kind": "API",
        "version_id": proof["flow_id"],
        "environment_id": proof["environment_id"],
    }
    binding = {"artifact_id": proof["id"], "digest": proof["digest"]}
    return project, item, binding


def _web_cases(client, project, *, fault=False, selected=(0, 1)):
    env = _environment(client, project)
    doc = _import(client, project, "shopping.md", "md", PRD)
    page = _snapshot(client, project, env)
    params = {"project_id": project}
    cases = []
    for index in selected:
        case = doc["requirements"][index]["cases"][0]
        if index == 0 and fault:
            case = _expect(
                client.patch(
                    f"{V1}/test-case-versions/{case['id']}",
                    params=params,
                    json={
                        "title": case["title"],
                        "scenario": case["scenario"],
                        "steps": case["steps"],
                        "expected": "验收故障注入：期望数量为 2",
                        "data": {**case["data"], "quantity": 2},
                    },
                ),
                201,
            )
        _case_review(client, params, case, "APPROVED")
        script = _make_script(client, project, page, case)
        _review_script(client, params, script)
        cases.append(
            (
                {"kind": "WEB", "version_id": case["id"], "environment_id": env},
                {"artifact_id": script["id"], "digest": script["digest"]},
            )
        )
    return cases


def _suite(client, project, name, *items):
    return _expect(
        client.post(
            SUITES,
            json={
                "project_id": project,
                "name": name,
                "items": items,
            },
        ),
        201,
    )


def _plan(client, project, name, *suites, **settings):
    return _expect(
        client.post(
            PLANS,
            json={
                "project_id": project,
                "name": name,
                "suite_ids": [suite["id"] for suite in suites],
                **settings,
            },
        ),
        201,
    )


def _body(project, source, *bindings, kind="PLAN"):
    return {
        "project_id": project,
        "source_kind": kind,
        "source_id": source["id"],
        "bindings": bindings,
    }


def _submit(client, body, *, key=None, code=202):
    return _expect(
        client.post(RUNS, json=body, headers={"Idempotency-Key": key or uuid4().hex}), code
    )


def _report(client, project, run_id):
    return _expect(client.get(f"{RUNS}/{run_id}", params={"project_id": project}), 200)


def _done(client, project, run_id, status):
    assert wait_until(lambda: _report(client, project, run_id)["status"] in FINAL, timeout=75)
    result = _report(client, project, run_id)
    assert result["status"] == status, result
    return result


@pytest.mark.requires_worker
def test_mcp_plan_launch_shares_rest_approval_and_idempotency(live_api, unique):
    client = live_api
    project, item, binding = _order(client, unique)
    suite = _suite(client, project, "orders-mcp", item)
    plan = _plan(client, project, "orders-mcp", suite)
    body = _body(project, plan, binding)
    key = uuid4().hex
    other = _project(client, unique)

    with pytest.raises(ProjectScopeMismatch):
        tool_start_plan_run(**{**body, "project_id": other}, idempotency_key=key)
    bad_binding = {**binding, "digest": "0" * 64}
    with pytest.raises(ApprovalRequired):
        tool_start_plan_run(**{**body, "bindings": [bad_binding]}, idempotency_key=key)

    accepted = tool_start_plan_run(**body, idempotency_key=key)
    run_id = accepted["task_id"]
    assert accepted == {"task_id": run_id, "project_id": project, "created": True}
    assert _submit(client, body, key=key, code=200)["task_id"] == run_id
    assert tool_start_plan_run(**body, idempotency_key=key)["created"] is False
    with pytest.raises(IdempotencyConflict):
        tool_start_plan_run(**{**body, "bindings": [bad_binding]}, idempotency_key=key)

    report = _done(client, project, run_id, "SUCCEEDED")
    assert tool_get_plan_run(project, run_id) == report
    assert report["summary"]["steps"] == 7
    assert report["summary"]["evidence"] == 1
    assert report["items"][0]["version_id"] == item["version_id"]


@pytest.mark.requires_worker
def test_mixed_plan_serial_order_replay_scope_and_frozen_report(live_api, unique):
    client = live_api
    project, api_item, api_binding = _order(client, unique)
    (cart, cart_binding), (password, password_binding) = _web_cases(client, project)
    api_suite = _suite(client, project, "orders", api_item)
    ui_suite = tool_create_test_suite(project_id=project, name="shopping", items=[cart, password])
    plan = tool_create_test_plan(
        project_id=project, name="mixed", suite_ids=[api_suite["id"], ui_suite["id"]]
    )
    assert _expect(client.get(f"{PLANS}/{plan['id']}", params={"project_id": project}), 200) == plan
    assert _expect(client.get(SUITES, params={"project_id": project}), 200)["total"] == 2
    body = _body(project, plan, api_binding, cart_binding, password_binding)
    key = uuid4().hex
    other = _project(client, unique)
    assert (
        client.post(
            PLANS,
            json={
                "project_id": other,
                "name": "outside",
                "suite_ids": [api_suite["id"]],
            },
        ).status_code
        == 403
    )
    invalid = {**password_binding, "digest": "0" * 64}
    _submit(client, _body(project, plan, api_binding, cart_binding, invalid), code=409)
    result = _submit(client, body, key=key)
    run_id = result["task_id"]
    assert _submit(client, body, key=key, code=200)["task_id"] == run_id
    conflict = _submit(
        client, _body(project, plan, api_binding, password_binding, cart_binding), key=key, code=409
    )
    assert conflict["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    assert client.get(f"{RUNS}/{run_id}", params={"project_id": other}).status_code == 403
    assert (
        client.post(
            f"{V1}/test-runs",
            json={
                "project_id": project,
                "preflight_id": api_binding["artifact_id"],
                "digest": api_binding["digest"],
            },
            headers={"Idempotency-Key": "standalone-conflict"},
        ).status_code
        == 409
    )
    run_task.apply_async(args=[result["items"][0]["task_id"]], retry=False)
    final = _done(client, project, run_id, "SUCCEEDED")
    assert final["summary"] == {
        "items": 3,
        "item_statuses": {"SUCCEEDED": 3},
        "attempts": 3,
        "steps": 15,
        "evidence": 3,
    }
    assert [entry["version_id"] for entry in final["items"]] == [
        api_item["version_id"],
        cart["version_id"],
        password["version_id"],
    ]
    attempts = [item["attempts"][0] for item in final["items"]]
    for before, after in zip(attempts, attempts[1:], strict=False):
        assert datetime.fromisoformat(before["finished_at"]) <= datetime.fromisoformat(
            after["started_at"]
        )
    assert _count(attempts[0]["run_id"]) == 7
    assert [step["http_status"] for step in attempts[0]["steps"]] == [
        200,
        201,
        200,
        200,
        409,
        200,
        200,
    ]
    assert [step["assertions_passed"] for step in attempts[0]["steps"]][-2:] == [1, 1]
    assert [attempt["steps"][-1]["key"] for attempt in attempts[1:]] == ["cart", "rejected"]
    assert all(attempt["cleanup_status"] == "CLEANED" for attempt in attempts)
    assert tool_get_plan_run(project, run_id) == final

    revised = _suite(client, project, "shopping", password, cart)
    newer = _plan(client, project, "mixed", revised, api_suite)
    assert newer["revision"] == 2 and revised["revision"] == 2
    _expect(
        client.patch(
            f"{V1}/environments/{cart['environment_id']}",
            params={"project_id": project},
            json={"allow_dynamic_actions": False},
        ),
        200,
    )
    assert _report(client, project, run_id) == final
    _submit(client, body, code=409)


@pytest.mark.requires_worker
@pytest.mark.parametrize("policy", ["STOP", "CONTINUE"])
def test_failure_applies_plan_policy_and_unifies_web_evidence(live_api, unique, policy):
    client = live_api
    project, api, api_binding = _order(client, unique)
    (fault, fault_binding), (password, password_binding) = _web_cases(client, project, fault=True)
    suite = _suite(client, project, "failure", api, fault, password)
    source, kind = (
        (suite, "SUITE")
        if policy == "STOP"
        else (_plan(client, project, "continue", suite, failure_policy=policy), "PLAN")
    )
    run = _submit(
        client, _body(project, source, api_binding, fault_binding, password_binding, kind=kind)
    )
    final = _done(client, project, run["task_id"], "FAILED")
    assert [item["status"] for item in final["items"][:2]] == ["SUCCEEDED", "FAILED"]
    third = final["items"][2]
    if policy == "STOP":
        assert third["status"] == "SKIPPED" and third["attempts"] == []
        assert third["reason_code"] == "PLAN_STOPPED_AFTER_ITEM"
        assert final["summary"]["attempts"] == 2 and final["summary"]["evidence"] == 4
    else:
        assert final["reason_code"] == "PLAN_COMPLETED_WITH_FAILURES"
        assert third["status"] == "SUCCEEDED" and third["attempts"][0]["steps"][-1]["key"] == "rejected"
        assert final["summary"]["attempts"] == 3 and final["summary"]["evidence"] == 5
    (failure,) = final["items"][1]["attempts"]
    assert failure["reason_code"] == "UI_ASSERTION_FAILED"
    assert failure["steps"][-1]["key"] == "cart" and failure["steps"][-1]["status"] == "FAILED"
    assert failure["evidence_status"] == "COMPLETE"
    assert {item["kind"] for item in failure["attachments"]} == {"SCREENSHOT", "PLAYWRIGHT_TRACE"}
    assert final["summary"]["steps"] == sum(
        len(attempt["steps"]) for item in final["items"] for attempt in item["attempts"]
    )


@pytest.mark.requires_worker
def test_cancel_active_plan_and_do_not_launch_waiting_items(live_api, unique):
    client = live_api
    project, api, binding = _order(client, unique, delay_ms=7000)
    ((web, web_binding),) = _web_cases(client, project, selected=(1,))
    suite = _suite(client, project, "cancel", api, web)
    plan = _plan(client, project, "cancel", suite, failure_policy="CONTINUE")
    run = _submit(client, _body(project, plan, binding, web_binding))
    run_id = run["task_id"]
    params = {"project_id": project}

    def request_started():
        head = _report(client, project, run_id)["items"][0]
        return (
            head["status"] == "RUNNING"
            and head["attempts"]
            and _count(head["attempts"][0]["run_id"])
        )

    assert wait_until(request_started, timeout=20)
    assert (
        client.post(f"{V1}/tasks/{run['items'][0]['task_id']}/cancel", params=params).status_code
        == 409
    )
    other = _project(client, unique)
    assert client.post(f"{RUNS}/{run_id}/cancel", params={"project_id": other}).status_code == 403
    assert _expect(client.post(f"{RUNS}/{run_id}/cancel", params=params), 200)["cancel_requested"]
    final = _done(client, project, run_id, "CANCELLED")
    assert _expect(client.post(f"{RUNS}/{run_id}/cancel", params=params), 200) == final
    first, waiting = final["items"]
    assert first["status"] == "CANCELLED" and waiting["status"] == "SKIPPED"
    (result,) = first["attempts"]
    assert result["cleanup_status"] == "CLEANED" and result["side_effects"] == "UNKNOWN"
    assert _count(result["run_id"]) == 1
    assert waiting["reason_code"] == "PLAN_CANCELLED" and not waiting["attempts"]


@pytest.mark.requires_worker
def test_reconcile_safe_prelaunch_failure_creates_new_attempt(live_api, unique, monkeypatch):
    _retry(live_api, unique, monkeypatch, False)


@pytest.mark.requires_worker
def test_collection_prelaunch_retry(live_api, unique, monkeypatch):
    _retry(live_api, unique, monkeypatch, True)


def _retry(live_api, unique, monkeypatch, collection):
    project, item, binding = _order(live_api, unique)
    if collection:
        item, binding = _collection(live_api, project, item["environment_id"])
    body = plan_runs.RunCreate(
        project_id=project, source_kind="SINGLE", item=item, bindings=[binding]
    )
    # Persist the state left by a confirmed pre-launch failure as a single transaction.
    # No broker delivery is sent until normal reconciliation handles this state.
    with get_sessionmaker()() as session:
        with monkeypatch.context() as patch:
            patch.setattr(session, "commit", session.flush)
            run, _ = plan_runs.submit(session, body, uuid4().hex, actor="fixture", request_id=None)
        task = session.scalar(select(AgentTask).where(AgentTask.plan_run_id == run.id))
        task.status, task.reason_code, task.attempt_count = "FAILED", "RUNNER_START_FAILED", 1
        run.status = "RUNNING"
        first_id = new_id("run")
        session.add(
            ExecutionRun(
                id=first_id,
                project_id=project,
                task_id=task.id,
                attempt=1,
                status="FAILED",
                reason_code="RUNNER_START_FAILED",
                deadline_at=utcnow() + timedelta(seconds=60),
                finished_at=utcnow(),
                cleanup_status="CLEANED",
                evidence_status="NOT_STARTED",
            )
        )
        session.commit()
    redispatch_queued.apply_async(retry=False)
    final = _done(live_api, project, run.id, "SUCCEEDED")
    attempts = final["items"][0]["attempts"]
    assert [result["attempt"] for result in attempts] == [1, 2]
    assert [result["status"] for result in attempts] == ["FAILED", "SUCCEEDED"]
    assert attempts[0]["run_id"] == first_id and attempts[0]["steps"] == []
    if not collection:
        assert _count(attempts[1]["run_id"]) == 7
    assert final["summary"]["steps"] == (1 if collection else 7) and final["summary"]["attempts"] == 2

NATIVE = f"{V1}/compatibility-runs"


def _collection(client, project, env, *, expected=200, title="read", csv="value\none\n", approve=True):
    import json

    doc = {
        "info": {"name": title, "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
        "item": [{"name": title, "request": {"method": "GET", "url": "{{base}}/openapi.json"},
                  "event": [{"listen": "test", "script": {"exec": [
                      f"pm.test('status', () => pm.response.to.have.status({expected}));"
                  ]}}]}],
    }
    row = _expect(client.post(f"{NATIVE}/import", json={
        "project_id": project, "environment_id": env, "kind": "postman",
        "source": json.dumps(doc), "csv": csv,
    }), 201)
    ref = row["run_id"]
    if approve:
        approved = _expect(client.post(f"{NATIVE}/{ref}/approve", json={
            "project_id": project, "digest": row["digest"], "for_plan": True,
        }), 200)
        assert approved["state"] == "PLAN_APPROVED"
    return ({"kind": "POSTMAN", "version_id": ref, "environment_id": env},
            {"artifact_id": ref, "digest": row["digest"]})


@pytest.mark.requires_worker
def test_collection_mixed_and_frozen(live_api, unique):
    client = live_api
    project, api, first = _order(client, unique)
    ((web, second),) = _web_cases(client, project, selected=(1,))
    env = api["environment_id"]
    item, binding = _collection(client, project, env)
    suite = _suite(client, project, "frozen", item)
    plan = _plan(client, project, "mixed", _suite(client, project, "pair", api, web), suite)
    body = _body(project, plan, first, second, binding)
    key = uuid4().hex
    rid = _submit(client, body, key=key)["task_id"]
    assert _submit(client, body, key=key, code=200)["task_id"] == rid
    result = _done(client, project, rid, "SUCCEEDED")
    assert [it["kind"] for it in result["items"]] == ["API", "WEB", "POSTMAN"]
    frozen = result["items"][-1]
    assert frozen["attempts"][0]["steps"][0]["http_status"] == 200
    assert frozen["attempts"][0]["evidence"]["kind"] == "POSTMAN_STEP_SUMMARY"
    replay = _body(project, _plan(client, project, "replay", suite), binding)
    before = _done(client, project, _submit(client, replay)["task_id"], "SUCCEEDED")
    for options in ({"title": "edited"}, {"csv": "value\ntwo\n"}):
        _, changed = _collection(client, project, env, approve=False, **options)
        _expect(client.post(f"{NATIVE}/{changed['artifact_id']}/approve", json={
            "project_id": project, "digest": binding["digest"], "for_plan": True,
        }), 409)
    after = _done(client, project, _submit(client, replay)["task_id"], "SUCCEEDED")
    assert before["manifest_sha256"] == after["manifest_sha256"]
    again = after["items"][0]
    for field in ("asset_id", "version_id", "script_sha256", "data_sha256", "approval_digest"):
        assert frozen[field] == again[field]
    assert _report(client, project, rid) == result
    ref = f"{NATIVE}/{binding['artifact_id']}"
    _expect(client.post(ref + "/start", json={"project_id": project}), 409)
    other = _project(client, unique)
    _expect(client.get(ref, params={"project_id": other}), 403)
    _expect(client.post(ref + "/cancel", json={"project_id": project}), 200)
    _submit(client, replay, code=409)


@pytest.mark.requires_worker
@pytest.mark.parametrize("policy", ["STOP", "CONTINUE"])
def test_collection_failure_policy(live_api, unique, policy):
    client = live_api
    project, api, _ = _order(client, unique)
    env = api["environment_id"]
    bad, first = _collection(client, project, env, expected=404)
    good, second = _collection(client, project, env)
    plan = _plan(client, project, policy, _suite(client, project, "pair", bad, good), failure_policy=policy)
    rid = _submit(client, _body(project, plan, first, second))["task_id"]
    failed, following = _done(client, project, rid, "FAILED")["items"]
    assert len(failed["attempts"]) == 1 and failed["reason_code"] == "COLLECTION_FAILED"
    assert following["status"] == ("SKIPPED" if policy == "STOP" else "SUCCEEDED")


@pytest.mark.requires_worker
def test_collection_scope_and_stale_approval(live_api, unique):
    client = live_api
    project, api, _ = _order(client, unique)
    env = api["environment_id"]
    item, binding = _collection(client, project, env)
    suite = _suite(client, project, "frozen", item)
    body = _body(project, suite, binding, kind="SUITE")
    other = _project(client, unique)
    foreign = {**item, "environment_id": _environment(client, other)}
    _expect(client.post(SUITES, json={"project_id": other, "name": "foreign", "items": [foreign]}), 403)
    mismatch = {**item, "environment_id": _environment(client, project)}
    _expect(client.post(SUITES, json={"project_id": project, "name": "wrong", "items": [mismatch]}), 400)
    _, changed = _collection(client, project, env, csv="value\ntwo\n")
    _submit(client, {**body, "bindings": [changed]}, code=400)
    _expect(client.patch(f"{V1}/environments/{env}", params={"project_id": project},
                         json={"variables": {"revision": "changed"}}), 200)
    _submit(client, body, code=409)
