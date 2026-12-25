"""Approval, provenance, and reproducible applications of both Skills templates."""

from copy import deepcopy

import pytest

from app.core.errors import Conflict, NotFound
from app.mcp.tools import tool_get_project_skill
from tests.integration.test_flow_preflight import _create, _prepare, _project
from tests.integration.test_knowledge import _document, _index
from tests.integration.test_knowledge import _review as review_knowledge
from tests.integration.test_plan_runs import (
    _body,
    _done,
    _plan,
    _submit,
    _suite,
    _web_cases,
)
from tests.integration.test_web_assets import V1, _expect

ROOT = f"{V1}/skills/versions"
ORDER = ["PAYMENT_REJECTED", "ORDER_CANCELLED", "NO_PAYMENTS"]
DIAGNOSIS = ["FAILED_STEP", "EVIDENCE_MATCH", "SEPARATE_FACTS"]
pytestmark = pytest.mark.requires_db


def create_skill(
    client,
    project,
    *,
    kind="ORDER_CONSISTENCY",
    checks=None,
    title=None,
    knowledge_id=None,
):
    order = kind == "ORDER_CONSISTENCY"
    return _expect(
        client.post(
            ROOT,
            json={
                "project_id": project,
                "key": "order-consistency" if order else "web-diagnosis",
                "title": title or ("订单交易一致性" if order else "Web 失败诊断"),
                "kind": kind,
                "checks": checks
                if checks is not None
                else ORDER
                if order
                else DIAGNOSIS,
                "knowledge_id": knowledge_id,
            },
        ),
        201,
    )


def action(client, project, version, action, body=None, *, status=200):
    return _expect(
        client.post(
            f"{ROOT}/{version['id']}/{action}",
            params={"project_id": project},
            json=body,
        ),
        status,
    )


def publish(client, project, version, *, scope="PUBLIC", confirmed=True, status=200):
    return action(
        client,
        project,
        version,
        "review",
        {
            "action": "PUBLISH",
            "visibility": scope,
            "confirm_public": confirmed,
        },
        status=status,
    )


def read_skill(client, project, version, *, status=200):
    return _expect(
        client.get(f"{ROOT}/{version['id']}", params={"project_id": project}), status
    )


def test_order_skill_validation_version_and_history(live_api, unique):
    project, _, complete_flow = _prepare(live_api, unique)
    other = _project(live_api, unique)
    flow_id = _create(live_api, complete_flow)
    draft = create_skill(live_api, project, checks=ORDER[:2])
    publish(live_api, project, draft, status=409)
    validation = action(live_api, project, draft, "validate")["validation"]
    assert validation["missing"] == ["NO_PAYMENTS"] and not validation["passed"]
    assert (
        validation["cases"][-1]["actual"] is True
        and not validation["cases"][-1]["passed"]
    )
    publish(live_api, project, draft, status=409)
    with pytest.raises(NotFound):
        tool_get_project_skill(project_id=project, key="order-consistency")

    v2 = create_skill(live_api, project)
    verified = action(live_api, project, v2, "validate")
    assert verified["validation"]["passed"]
    assert [case["actual"] for case in verified["validation"]["cases"]] == [
        True,
        False,
        False,
        False,
    ]
    publish(live_api, project, v2, confirmed=False, status=400)
    publish(live_api, project, v2)
    assert tool_get_project_skill(project_id=project, key=v2["key"])["id"] == v2["id"]
    with pytest.raises(NotFound):
        tool_get_project_skill(project_id=other, key=v2["key"])
    read_skill(live_api, other, v2, status=403)

    incomplete = deepcopy(complete_flow)
    incomplete["name"] = "order-without-payment-record-check"
    incomplete["steps"] = incomplete["steps"][:-1]
    incomplete_id = _create(live_api, incomplete)
    use = action(live_api, project, v2, "uses", {"target_id": incomplete_id})
    assert [check["passed"] for check in use["result"]["checks"]] == [True, True, False]
    use_body = {"target_id": flow_id, "draft_checks": ORDER}
    successful = action(live_api, project, v2, "uses", use_body)
    assert successful["result"]["passed"] and successful["skill_version_id"] == v2["id"]
    assert action(live_api, project, v2, "uses", use_body) == successful

    v3 = create_skill(live_api, project, title="订单交易一致性第二次发布")
    action(live_api, project, v3, "validate")
    publish(live_api, project, v3)
    assert tool_get_project_skill(project_id=project, key=v2["key"])["id"] == v3["id"]
    historical = read_skill(live_api, project, v2)
    assert historical["status"] == "SUPERSEDED" and len(historical["usages"]) == 2
    action(live_api, project, v2, "uses", {"target_id": flow_id}, status=409)
    action(live_api, project, v3, "review", {"action": "WITHDRAW"})
    with pytest.raises(NotFound):
        tool_get_project_skill(project_id=project, key=v3["key"])
    assert read_skill(live_api, project, v2)["usages"] == historical["usages"]


@pytest.mark.requires_worker
def test_web_skill_checks_real_failure_and_pins_evidence(live_api, unique):
    project = _project(live_api, unique)
    ((item, binding),) = _web_cases(live_api, project, fault=True, selected=(0,))
    suite = _suite(live_api, project, "skills-expected-cart-failure", item)
    plan = _plan(live_api, project, "skills-expected-cart-failure", suite)
    accepted = _submit(live_api, _body(project, plan, binding))
    report = _done(live_api, project, accepted["task_id"], "FAILED")
    run = report["items"][0]["attempts"][0]

    version = create_skill(live_api, project, kind="WEB_DIAGNOSIS")
    assert action(live_api, project, version, "validate")["validation"]["passed"]
    publish(live_api, project, version)
    assert (
        tool_get_project_skill(project_id=project, key="web-diagnosis")["id"]
        == version["id"]
    )
    diagnosis = {
        "failed_step": "cart",
        "reason_code": "UI_ASSERTION_FAILED",
        "observed_facts": "购物车的数量断言未通过",
        "possible_causes": "核对预期数量和页面显示值",
    }
    failed = action(
        live_api,
        project,
        version,
        "uses",
        {
            "target_id": run["run_id"],
            "diagnosis": diagnosis,
        },
    )
    assert [check["passed"] for check in failed["result"]["checks"]] == [
        True,
        False,
        True,
    ]
    diagnosis["evidence_sha256"] = run["evidence"]["sha256"]
    checked = action(
        live_api,
        project,
        version,
        "uses",
        {
            "target_id": run["run_id"],
            "diagnosis": diagnosis,
        },
    )
    assert checked["result"]["passed"] and checked["target_kind"] == "WEB_RUN"
    assert checked["diagnosis"]["evidence_sha256"] == run["evidence"]["sha256"]
    assert checked in read_skill(live_api, project, version)["usages"]


def test_local_and_revoked_knowledge_cannot_be_read_through_skill(client, unique):
    project = _project(client, unique)
    doc = _document(client, project, "Skills 合成规则", "规则：订单取消后禁止支付。")
    source = _index(client, project, doc["id"])
    review_knowledge(client, project, source["id"])
    version = create_skill(client, project, knowledge_id=source["id"])
    action(client, project, version, "validate")
    publish(client, project, version, status=403)
    publish(client, project, version, scope="LOCAL")
    with pytest.raises(NotFound):
        tool_get_project_skill(project_id=project, key=version["key"])

    review_knowledge(
        client, project, source["id"], visibility="PUBLIC", confirm_public=True
    )
    newer = create_skill(client, project, knowledge_id=source["id"])
    action(client, project, newer, "validate")
    publish(client, project, newer)
    exported = tool_get_project_skill(project_id=project, key=newer["key"])
    assert exported["knowledge"]["id"] == source["id"]
    review_knowledge(client, project, source["id"], action="WITHDRAW")
    with pytest.raises(Conflict):
        tool_get_project_skill(project_id=project, key=newer["key"])
