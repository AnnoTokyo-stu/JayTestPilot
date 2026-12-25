"""Acceptance for reviewed fixture versions and source-linked coverage."""

import pytest

from app.mcp.tools import (
    tool_get_case_version_diff,
    tool_get_requirement_coverage,
    tool_list_shared_fixtures,
    tool_run_preflight,
)
from tests.integration.test_api_runner import _count, _result
from tests.integration.test_flow_preflight import _project
from tests.integration.test_plan_runs import _done, _order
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
from tests.integration.test_web_assets import _submit as _submit_web

FIXTURES = f"{V1}/shared-fixtures"


def _fixture(client, project_id, values, code=201):
    return _expect(
        client.post(
            FIXTURES,
            json={
                "project_id": project_id,
                "name": "order-sample",
                "values": values,
            },
        ),
        code,
    )


def _review_fixture(client, fixture, *, decision="APPROVE", digest=None, code=200):
    return _expect(
        client.post(
            f"{FIXTURES}/{fixture['id']}/review",
            params={"project_id": fixture["project_id"]},
            json={"decision": decision, "digest": digest or fixture["digest"]},
        ),
        code,
    )


def _plan_run(client, project, item, proof, key):
    run = _expect(
        client.post(
            f"{V1}/plan-runs",
            headers={"Idempotency-Key": key},
            json={
                "project_id": project,
                "source_kind": "SINGLE",
                "item": item,
                "bindings": [{"artifact_id": proof["id"], "digest": proof["digest"]}],
            },
        ),
        202,
    )
    return _done(client, project, run["task_id"], "SUCCEEDED")


@pytest.mark.requires_worker
def test_fixture_rebind_pins_reviewed_versions_in_real_plan_runs(live_api, unique):
    client = live_api
    project, item, legacy_binding = _order(client, unique)
    params = {"project_id": project}
    first = _fixture(client, project, {"count": 2})
    other = _project(client, unique)
    cross_project = _review_fixture(client, first | {"project_id": other}, code=403)
    assert cross_project["error"]["code"] == "PROJECT_SCOPE_MISMATCH"
    denied = _fixture(client, project, {"settings": {"password": "synthetic"}}, code=400)
    assert denied["error"]["code"] == "VALIDATION_ERROR"
    _review_fixture(client, first, digest="0" * 64, code=409)

    def request(fixture, key="count"):
        return {
            **params,
            "flow_id": item["version_id"],
            "environment_id": item["environment_id"],
            "fixture_bindings": {"quantity": {"version_id": fixture["id"], "key": key}},
        }

    def preflight(fixture, code=201, key="count"):
        return _expect(client.post(f"{V1}/preflight-runs", json=request(fixture, key)), code)

    assert preflight(first, code=409)["error"]["code"] == "APPROVAL_REQUIRED"
    assert _review_fixture(client, first)["review_status"] == "APPROVED"
    preflight(first, code=400, key="missing")
    preflight(_fixture(client, other, {"count": 5}), code=403)
    proof1 = preflight(first)
    assert proof1["fixture_bindings"]["quantity"]["revision"] == 1
    assert proof1["ir"]["steps"][1]["inputs"]["body.quantity"]["value"] == 2
    assert proof1["status"] == "PASSED"

    def approve_preflight(proof, *, digest=None, code=200):
        return _expect(
            client.post(
                f"{V1}/preflight-runs/{proof['id']}/review",
                params=params,
                json={"decision": "APPROVE", "digest": digest or proof["digest"]},
            ),
            code,
        )

    approve_preflight(proof1)
    report1 = _plan_run(client, project, item, proof1, "fixture-v1")
    second = _fixture(client, project, {"count": 3})
    assert second["revision"] == 2
    assert preflight(second, code=409)["error"]["code"] == "APPROVAL_REQUIRED"
    assert _review_fixture(client, second)["review_status"] == "APPROVED"
    metadata = tool_run_preflight(**request(second))
    proof2 = _expect(client.get(f"{V1}/preflight-runs/{metadata['id']}", params=params), 200)
    assert proof2["fixture_bindings"] == metadata["fixture_bindings"]
    assert proof2["ir"]["steps"][1]["inputs"]["body.quantity"]["value"] == 3
    assert proof2["script_sha256"] != proof1["script_sha256"]
    approve_preflight(proof2, digest=proof1["digest"], code=409)
    approve_preflight(proof2)
    report2 = _plan_run(client, project, item, proof2, "fixture-v2")
    for report, fixture, proof in ((report1, first, proof1), (report2, second, proof2)):
        (entry,) = report["items"]
        (attempt,) = entry["attempts"]
        assert entry["fixture_bindings"] == attempt["fixture_bindings"] == proof["fixture_bindings"]
        assert attempt["fixture_bindings"]["quantity"]["version_id"] == fixture["id"]
        assert [step["assertions_passed"] for step in attempt["steps"]][-2:] == [1, 1]
        assert _count(attempt["run_id"]) == 7
    assert (
        _expect(client.get(f"{V1}/plan-runs/{report1['task_id']}", params=params), 200) == report1
    )
    assert preflight(first)["fixture_bindings"] == proof1["fixture_bindings"]
    rejected = _fixture(client, project, {"count": 4})
    assert _review_fixture(client, rejected, decision="REJECT")["review_status"] == "REJECTED"
    preflight(rejected, code=409)
    assert _expect(client.get(FIXTURES, params=params), 200) == tool_list_shared_fixtures(project)
    assert _expect(client.get(f"{FIXTURES}/{first['id']}", params=params), 200)["values"] == {
        "count": 2
    }
    legacy = _expect(
        client.get(f"{V1}/preflight-runs/{legacy_binding['artifact_id']}", params=params), 200
    )
    assert legacy["approval_status"] == "APPROVED" and legacy["fixture_bindings"] is None


@pytest.mark.requires_worker
def test_field_diff_and_source_linked_coverage_follow_current_versions(live_api, unique):
    client = live_api
    project, other = _project(client, unique), _project(client, unique)
    params = {"project_id": project}
    doc = _import(client, project, "coverage.md", "md", PRD)
    purchase, login, pending = doc["requirements"]
    cart, password = purchase["cases"][0], login["cases"][0]
    _case_review(client, params, cart, "APPROVED")
    _case_review(client, params, password, "APPROVED")
    req_review = f"{V1}/requirements/{pending['id']}/review"
    _expect(client.post(req_review, params=params, json={}), 400)
    _expect(
        client.post(req_review, params=params, json={"confirmation": "需求已确认，暂缺用例"}), 200
    )
    env = _environment(client, project)
    page = _snapshot(client, project, env)
    script = _make_script(client, project, page, cart)
    _review_script(client, params, script)
    task = _submit_web(client, params, script, "coverage-cart")
    run = _result(client, task["task_id"], project, "SUCCEEDED")

    def coverage(document_id=None):
        query = params | ({"document_id": document_id} if document_id else {})
        return _expect(client.get(f"{V1}/requirement-coverage", params=query), 200)

    report = coverage()
    assert report["summary"] == {
        "requirements": 3,
        "reviewed": 3,
        "covered": 2,
        "script_ready": 1,
        "execution_passed": 1,
        "coverage_ratio": 2 / 3,
    }
    purchase_row = next(
        row for row in report["requirements"] if row["requirement_id"] == purchase["id"]
    )
    assert purchase_row["document_id"] == doc["id"]
    assert purchase_row["source_location"] == purchase["source_location"]
    assert purchase_row["cases"][0]["latest_run"]["id"] == run["run_id"]
    mcp = tool_get_requirement_coverage(project)
    assert report["summary"] == mcp["summary"] and report["requirements"] == mcp["requirements"]
    _expect(
        client.get(
            f"{V1}/requirement-coverage",
            params={
                "project_id": other,
                "document_id": doc["id"],
            },
        ),
        403,
    )

    # A newly generated, pending script supersedes approval without deleting the prior run.
    _make_script(client, project, page, cart)
    assert coverage()["summary"]["script_ready"] == 0
    assert coverage()["summary"]["execution_passed"] == 1
    edited = _expect(
        client.patch(
            f"{V1}/test-case-versions/{cart['id']}",
            params=params,
            json={
                "title": cart["title"],
                "scenario": cart["scenario"],
                "steps": cart["steps"],
                "expected": "购物车断言数量为 2",
                "data": {**cart["data"], "quantity": 2},
            },
        ),
        201,
    )
    diff_url = f"{V1}/test-case-versions/{edited['id']}/diff"
    diff = _expect(client.get(diff_url, params=params | {"compare_to": cart["id"]}), 200)
    assert diff == tool_get_case_version_diff(project, edited["id"], cart["id"])
    assert {change["path"] for change in diff["changes"]} == {"/expected", "/data/quantity"}
    assert {"path": "/data/quantity", "op": "replace", "before": 1, "after": 2} in diff["changes"]
    _expect(client.get(diff_url, params=params | {"compare_to": password["id"]}), 400)
    _expect(client.get(diff_url, params={"project_id": other, "compare_to": cart["id"]}), 403)
    assert coverage()["summary"]["covered"] == 1
    assert coverage()["summary"]["execution_passed"] == 0
    assert _expect(client.get(f"{V1}/test-runs/{run['run_id']}", params=params), 200) == run

    updated_doc = _import(client, project, "coverage.md", "md", PRD + "\n# 新版来源")
    assert updated_doc["revision"] == 2
    assert coverage()["summary"]["coverage_ratio"] is None
    assert coverage(doc["id"])["summary"]["coverage_ratio"] == 1 / 3
