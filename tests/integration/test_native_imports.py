"""Guard frozen imports, model drafts and the shared performance admission lock."""

import json
from pathlib import Path

import pytest

from app.core.config import get_settings
from app.workers import native_jobs, perf_jobs
from tests.integration.test_enterprise_access import (
    API,
    enterprise_fixture,  # noqa: F401
    ok,
    setup_org,
)
from tests.integration.test_enterprise_packages import make_task, provider  # noqa: F401

pytestmark = pytest.mark.requires_db
BASE = API + "/compatibility-runs"
FIXTURES = Path(__file__).parents[1] / "fixtures" / "phase5"


def fixture(name):
    return (FIXTURES / name).read_bytes().decode()


def test_native_preflight_quota_and_replay(enterprise, monkeypatch):
    client, bootstrap, settings, unique = enterprise
    settings.setenv("JayTestPilot_PERF_ENABLED", "true")
    get_settings.cache_clear()
    label = unique("native")
    _, admin, (project, other) = setup_org(client, bootstrap, label, label)
    env = ok(client.post(f"{API}/projects/{project}/environments", headers=admin, json={
        "name": label, "base_url": "http://sut-a:8001",
    }), 201)["id"]
    context = {"project_id": project}
    data = dict(context, environment_id=env, source=fixture("pass.jmx"), kind="jmeter",
                csv=fixture("items.csv"))

    def post(path, body, status=200):
        return ok(client.post(path, json=body, headers=admin), status)

    post(BASE + "/import", {**data, "project_id": other}, 403)
    for changes, expected in [
        ({"csv": ""}, "CONFIG_REQUIRED"),
        ({"source": data["source"].replace("CSVDataSet", "UnsupportedPlugin")}, "UNSUPPORTED"),
        ({"source": data["source"].replace("items.csv", "../items.csv")}, "UNSUPPORTED"),
        ({"source": data["source"].replace("127.0.0.1", "example.invalid")}, "UNSUPPORTED"),
    ]:
        invalid = {**data, **changes}
        assert post(BASE + "/preflight", invalid)["entries"][0]["status"] == expected
        post(BASE + "/import", invalid, 400)
    collection = dict(data, kind="postman", source=fixture("pass.postman_collection.json"),
                      environment=fixture("environment.json"))
    assert post(BASE + "/preflight", dict(collection, index=1))["entries"][1]["status"] == "CONFIG_REQUIRED"
    post(BASE + "/import", dict(collection, source=collection["source"].replace("pm.test", "other")), 400)
    jobs = []
    monkeypatch.setattr(native_jobs, "dispatch", jobs.append)
    monkeypatch.setattr(perf_jobs, "dispatch", jobs.append)
    row = post(BASE + "/import", data, 201)
    path = BASE + "/" + row["run_id"]
    post(path + "/start", context, 409)
    post(path + "/approve", dict(context, digest=row["digest"]))
    perf = API + "/performance-runs"
    scenario = post(perf, dict(context, environment_id=env, scenario={}), 201)
    k6 = perf + "/" + scenario["id"]
    post(k6 + "/approve", dict(context, digest=scenario["digest"]))
    for _ in range(2):
        post(path + "/start", context, 202)
    assert jobs == [row["run_id"]]
    post(k6 + "/start", context, 409)
    post(path + "/cancel", context)
    post(k6 + "/start", context, 202)
    second = post(BASE + "/import", data, 201)
    path = BASE + "/" + second["run_id"]
    post(path + "/approve", dict(context, digest=second["digest"]))
    post(path + "/start", context, 409)
    post(k6 + "/cancel", context)


def test_model_draft_requires_review(enterprise, provider, monkeypatch):  # noqa: F811
    client, bootstrap, settings, unique = enterprise
    base, upstream = provider
    label = unique("native-ai")
    _, admin, (project, _) = setup_org(client, bootstrap, label, label)
    task = make_task(client, admin, project, unique("draft"), monkeypatch)
    env = ok(client.post(f"{API}/projects/{project}/environments", headers=admin, json={
        "name": label, "base_url": "http://sut-a:8001",
    }), 201)["id"]

    def reply(method, path, headers, raw):
        assert "fixture-private" not in raw.decode()
        answer = json.dumps([{"index": 0, "status": 200, "case": "查询商品"}])
        return 200, {"choices": [{"message": {"content": answer}}],
                     "usage": {"prompt_tokens": 9, "completion_tokens": 7}}

    upstream["reply"] = reply
    settings.setenv("JayTestPilot_MODEL_ROUTES", json.dumps({project: {
        "primary": {"kind": "local", "base_url": base + "/local", "model": "fixture-local"},
        "daily_requests": 2,
    }}))
    get_settings.cache_clear()
    source = {"openapi": "3.0.0", "paths": {"/items/alpha": {"get": {"description": "fixture-private"}}}}
    upstream["reply"] = lambda *_: (200, {"choices": [{"message": {"content": "not-json"}}],
                                         "usage": {"prompt_tokens": 9, "completion_tokens": 1}})
    invalid = client.post(BASE + "/generate", headers=admin, json={
        "project_id": project, "task_id": task, "source": json.dumps(source), "confirm_model_call": True,
    })
    assert invalid.status_code == 400 and "not-json" not in invalid.text
    assert ok(client.get(BASE, headers=admin, params={"project_id": project, "kind": "postman"}), 200) == []
    upstream["reply"] = reply
    draft = ok(client.post(BASE + "/generate", headers=admin, json={
        "project_id": project, "task_id": task, "source": json.dumps(source), "confirm_model_call": True,
    }), 200)
    assert "status(200)" in draft["source"]
    row = ok(client.post(BASE + "/import", headers=admin, json={
        "project_id": project, "environment_id": env, "source": draft["source"], "kind": "postman",
    }), 201)
    assert row["state"] == "PENDING_REVIEW"
    assert client.post(BASE + "/" + row["run_id"] + "/start", headers=admin,
                       json={"project_id": project}).status_code == 409
