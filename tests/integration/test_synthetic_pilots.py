"""Exercise the approved TCP pilot and ownership boundaries against PostgreSQL."""

import base64
from hashlib import sha256

import pytest
from pilots.runner import execute

from app.core.config import get_settings
from tests.integration.test_enterprise_access import (
    API,
    account,
    bearer,
    enterprise_fixture,  # noqa: F401
    grant,
    member,
    ok,
    setup_org,
)

pytestmark = pytest.mark.requires_db
PILOT = API + "/synthetic-pilots"
WORKER = API + "/synthetic-pilot-worker"


def test_tcp_pilot_approval_leases_and_evidence(enterprise):
    client, bootstrap, settings, unique = enterprise
    label = unique("synthetic")
    org, admin, (project, other) = setup_org(client, bootstrap, label, label)
    reviewer, review_token = account(client, bootstrap, label + "-reviewer")
    runner, runner_token = account(client, bootstrap, label + "-worker", "runner")
    outsider, outside_token = account(client, bootstrap, label + "-other", "runner")
    for who, role in ((reviewer, "reviewer"), (runner, "operator"), (outsider, "operator")):
        member(client, bootstrap, org, who["id"])
        grant(client, admin, org, project, who["id"], role)
    headers = bearer(runner_token)
    review = bearer(review_token)
    env = ok(client.post(f"{API}/projects/{project}/environments", headers=admin, json={
        "name": label, "base_url": "http://sut-a:8001",
    }), 201)["id"]
    context = {"project_id": project}
    payload = {**context, "environment_id": env, "scenario": {"kind": "TCP", "expected_count": 3}}
    assert client.post(PILOT, headers=admin, json=payload).status_code == 404
    settings.setenv("JayTestPilot_PILOT_ENABLED", "true")
    get_settings.cache_clear()

    def draft():
        row = ok(client.post(PILOT, headers=admin, json=payload), 201)
        return f"{PILOT}/{row['id']}", f"{WORKER}/{row['id']}", row

    url, worker, row = draft()
    approval = {**context, "digest": row["digest"]}
    assert client.post(worker + "/claim", headers=headers, params=context).status_code == 409
    assert client.post(url + "/approve", headers=admin, json=approval).status_code == 403
    assert client.post(url + "/approve", headers=review, json={**approval, "digest": "a" * 64}).status_code == 409
    ok(client.post(url + "/approve", headers=review, json=approval), 200)
    assert client.post(worker + "/claim", headers=admin, params=context).status_code == 401
    assert client.post(worker + "/claim", headers=headers, params={"project_id": other}).status_code == 403

    class Transport:
        def call(self, action, body=None):
            method = "GET" if body is None else "POST"
            return ok(client.request(method, f"{worker}/{action}", headers=headers, params=context, json=body), 200)

    result = execute(Transport(), {})
    assert result["state"] == "FAILED" and result["result"]["reason"] == "COUNT_MISMATCH"
    assert result["result"]["observed_count"] == 2 and result["result"]["cleanup"] == "VERIFIED"
    assert len(result["result"]["trace_sha256"]) == 64
    assert client.get(worker + "/lease", headers=bearer(outside_token), params=context).status_code == 403
    assert client.get(url, headers=admin, params={"project_id": other}).status_code == 404
    assert client.post(worker + "/complete", headers=headers, params=context, json={
        "outcome": "OBSERVED", "observed_count": 3, "elapsed_ms": 1,
        "cleanup": "VERIFIED", "trace": ["CLEANED"],
    }).json() == result

    path, assigned, pending = draft()
    ok(client.post(path + "/approve", headers=review, json={**context, "digest": pending["digest"]}), 200)
    ok(client.post(assigned + "/claim", headers=headers, params=context), 200)
    ok(client.post(path + "/cancel", headers=admin, json=context), 200)
    assert client.get(assigned + "/lease", headers=headers, params=context).json()["cancel_requested"]
    cancelled = ok(client.post(assigned + "/complete", headers=headers, params=context, json={
        "outcome": "CANCELLED", "elapsed_ms": 1, "cleanup": "VERIFIED", "trace": ["CLEANED"],
    }), 200)
    assert cancelled["state"] == "CANCELLED"


@pytest.mark.parametrize("kind", ["ANDROID", "IOS", "WECHAT"])
def test_mobile_approval_archive_and_visual_check(enterprise, kind):
    client, bootstrap, settings, unique = enterprise
    settings.setenv("JayTestPilot_PILOT_ENABLED", "true")
    get_settings.cache_clear()
    label = unique("mobile")
    org, admin, (project, other) = setup_org(client, bootstrap, label, label)
    reviewer, review_token = account(client, bootstrap, label + "-reviewer")
    runner, runner_token = account(client, bootstrap, label + "-worker", "runner")
    for who, role in ((reviewer, "reviewer"), (runner, "operator")):
        member(client, bootstrap, org, who["id"])
        grant(client, admin, org, project, who["id"], role)
    env = ok(client.post(f"{API}/projects/{project}/environments", headers=admin, json={
        "name": label, "base_url": "http://sut-a:8001",
    }), 201)["id"]
    context = {"project_id": project}
    steps = ["INCREMENTED"] * 2
    photo = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    image = base64.b64decode(photo)
    digest = sha256(image).hexdigest()
    plan = {"recording": steps, "package_sha256": "b" * 64}

    driver = "wechat" if kind == "WECHAT" else "appium"
    if kind == "WECHAT":
        plan["version"] = "cart-v1"

    def draft(**params):
        return client.post(PILOT, headers=admin, json={
            **context, "environment_id": env, "scenario": {"kind": kind, driver: {**plan, **params}},
        })

    assert draft(recording=["SHELL"]).status_code == 400
    assert draft(package_sha256="invalid").status_code == 400
    cases = [(digest, "PASSED"), ("0" * 64, "VISUAL_MISMATCH")]
    if kind == "WECHAT":
        assert draft(version="../invalid").status_code == 400
        cases.append((digest, "BUILD_MISMATCH"))
    for visual, reason in cases:
        row = ok(draft(visual_sha256=visual), 201)
        url = f"{PILOT}/{row['id']}"
        worker = f"{WORKER}/{row['id']}"
        approval = {**context, "digest": row["digest"]}
        assert client.post(url + "/approve", headers=admin, json=approval).status_code == 403
        ok(client.post(url + "/approve", headers=bearer(review_token), json=approval), 200)
        auth = {"headers": bearer(runner_token), "params": context}
        claimed = ok(client.post(worker + "/claim", **auth), 200)
        assert claimed["scenario"][driver] == {**plan, "visual_sha256": visual}
        body = {"outcome": "OBSERVED", "observed_count": 2, "elapsed_ms": 10,
                "cleanup": "VERIFIED", "trace": ["OPENED", *steps, "OBSERVED", "CLEANED"],
                "screenshot_b64": photo, "device_sha256": "a" * 64}
        if kind == "WECHAT" and reason != "BUILD_MISMATCH":
            body["device_sha256"] = plan["package_sha256"]
        for bad in (image[:8], image[:-8], image[:40] + bytes([image[40] ^ 1]) + image[41:]):
            broken = {**body, "screenshot_b64": base64.b64encode(bad).decode()}
            assert client.post(worker + "/complete", **auth, json=broken).status_code == 400
        done = ok(client.post(worker + "/complete", **auth, json=body), 200)
        assert done["state"] == ("SUCCEEDED" if reason == "PASSED" else "FAILED")
        assert done["result"]["reason"] == reason
        assert done["result"]["recording"] == steps
        assert done["result"]["screenshot_sha256"] == digest
        assert client.get(url + "/screenshot", headers=admin, params=context).content == image
        assert client.get(url + "/screenshot", headers=admin, params={"project_id": other}).status_code == 404


@pytest.mark.parametrize("kind", ["TCP", "WEBSOCKET", "MQTT"])
@pytest.mark.parametrize("case", ["NORMAL", "INVALID", "TIMEOUT", "RECONNECT"])
def test_protocol_sessions(enterprise, kind, case):
    client, bootstrap, settings, unique = enterprise
    label = unique("synthetic")
    org, admin, (project, other) = setup_org(client, bootstrap, label, label)
    reviewer, review_token = account(client, bootstrap, label + "-reviewer")
    runner, runner_token = account(client, bootstrap, label + "-worker", "runner")
    for who, role in ((reviewer, "reviewer"), (runner, "operator")):
        member(client, bootstrap, org, who["id"])
        grant(client, admin, org, project, who["id"], role)
    headers = bearer(runner_token)
    review = bearer(review_token)
    env = ok(client.post(f"{API}/projects/{project}/environments", headers=admin, json={
        "name": label, "base_url": "http://sut-a:8001",
    }), 201)["id"]
    context = {"project_id": project}
    scenario = {"kind": kind, "protocol_case": case}
    payload = {**context, "environment_id": env, "scenario": scenario}
    settings.setenv("JayTestPilot_PILOT_ENABLED", "true")
    get_settings.cache_clear()

    for field in ("endpoint", "topic", "payload"):
        bad = {**payload, "scenario": {**scenario, field: "forbidden"}}
        assert client.post(PILOT, headers=admin, json=bad).status_code == 400
    row = ok(client.post(PILOT, headers=admin, json=payload), 201)
    url, worker = f"{PILOT}/{row['id']}", f"{WORKER}/{row['id']}"
    ok(client.post(url + "/approve", headers=review, json={**context, "digest": row["digest"]}), 200)

    class Transport:
        def call(self, action, body=None):
            method = "GET" if body is None else "POST"
            return ok(client.request(method, f"{worker}/{action}", headers=headers, params=context, json=body), 200)

    result = execute(Transport(), {})
    evidence = result["result"]
    expected = {"INVALID": "INVALID_MESSAGE", "TIMEOUT": "RUNNER_TIMEOUT"}.get(case, "PASSED")
    assert evidence["reason"] == expected, evidence
    assert result["state"] == {"INVALID": "FAILED", "TIMEOUT": "TIMEOUT"}.get(case, "SUCCEEDED")
    assert evidence["protocol"] == kind and evidence["protocol_case"] == case
    assert evidence["cleanup"] == "VERIFIED" and evidence["events"][-1] == "DRAINED"
    opening = ["OPEN", "SUBACK", "TX"] if kind == "MQTT" else ["OPEN", "TX"]
    events = [*opening, "DROP"] if case == "RECONNECT" else []
    events.extend(opening)
    if kind == "MQTT":
        events.append("UNSUBACK")
    events.extend([{"INVALID": "RX_BAD", "TIMEOUT": "DEADLINE"}.get(case, "RX_OK"), "DRAINED"])
    assert evidence["events"] == events
    assert client.get(url, headers=admin, params={"project_id": other}).status_code == 404
    assert ok(client.get(url, headers=admin, params=context), 200)["result"] == evidence
