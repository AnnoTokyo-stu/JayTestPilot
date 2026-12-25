"""Run v2.1 and CLI-migrated v3 against the isolated, synthetic order fixture."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from app import postman
from app.core.errors import ValidationFailed
from tests.conftest import wait_until
from tests.integration.test_web_assets import V1, _expect

BASE = V1 + "/compatibility-runs"
FIX = Path(__file__).parents[1] / "fixtures" / "phase6"


def source(version):
    if version == 2:
        return (FIX / "nested.postman_collection.json").read_text()
    root = FIX / "postman-v3"
    return json.dumps({"v3_files": {f.relative_to(root).as_posix(): f.read_text()
                                    for f in root.rglob("*.yaml")}})


def test_v3_ambiguous_order():
    path = "catalog/samples/lookup.request.yaml"
    for replacement in ("", "order: 1000"):
        files = json.loads(source(3))
        files["v3_files"][path] = files["v3_files"][path].replace("order: 2000", replacement)
        with pytest.raises(ValidationFailed, match="同级顺序"):
            postman.flatten(files)
    del files["v3_files"]["catalog/samples/preview.request.yaml"]
    files["v3_files"][path] = files["v3_files"][path].replace("order: 1000", "")
    assert len(postman.flatten(files)["item"]) == 1


def test_v3_strict_migration():
    doc = postman.flatten(json.loads(source(3)))
    assert [i["name"] for i in doc["item"]] == ["catalog/samples/preview", "catalog/samples/lookup"]
    for suffix in ("method: GET", "scripts: []", "name: &alias hello", "order: 1000"):
        files = json.loads(source(3))
        files["v3_files"]["catalog/samples/preview.request.yaml"] += "\n" + suffix
        with pytest.raises(ValidationFailed):
            postman.flatten(files)


@pytest.mark.requires_worker
@pytest.mark.parametrize(("version", "index", "failed"), [(2, None, False), (3, None, False),
                                                       (3, 0, False), (2, None, True), (4, None, False)])
def test_reviewed_collection(live_api, unique, version, index, failed):
    def post(path, data, status=200):
        return _expect(live_api.post(path, json=data), status)

    project = post(V1 + "/projects", {"name": unique("nested")}, 201)["id"]
    context = {"project_id": project}
    env = post(f"{V1}/projects/{project}/environments", {
        "name": unique("catalog"), "base_url": "http://sut-a:8001",
    }, 201)["id"]
    text = source(version)
    if version == 4:
        doc = postman.draft_input(text)
        for item in doc["item"]:
            item.pop("event")
        text = json.dumps(postman.compose_draft(doc, [
            {"index": 0, "case": "preview", "status": 200, "extract": {"field": "sku", "as": "found"}},
            {"index": 1, "case": "lookup", "status": 200},
        ]))
    if failed:
        text = text.replace("status(200)", "status(201)", 1)
    data = dict(context, environment_id=env, source=text, kind="postman", csv="sku\nalpha\nbeta\n",
                environment=json.dumps({"values": [{"key": "sku", "value": "overridden"}]}), index=index)
    entries = post(BASE + "/preflight", data)["entries"]
    assert entries[0]["status"] == "READY"
    assert entries[1]["status"] == "READY"
    assert post(BASE + "/preflight", dict(data, index=1))["entries"][1]["status"] == "CONFIG_REQUIRED"
    post(BASE + "/import", dict(data, index=1), 400)
    post(BASE + "/import", dict(data, source=text.replace("pm.test", "unknown")), 400)
    row = post(BASE + "/import", data, 201)
    path = BASE + "/" + row["run_id"]
    approval = dict(context, digest=row["digest"])
    post(path + "/start", context, 409)
    post(path + "/approve", dict(context, digest="0" * 64), 409)
    post(path + "/approve", dict(approval, for_plan=True), 400)
    post(path + "/approve", approval)
    post(path + "/start", context, 202)

    def final():
        run = _expect(live_api.get(path, params=context), 200)
        return run if run["state"] not in ("QUEUED", "RUNNING") else None

    assert wait_until(final)
    run = final()
    assert run["cleanup"] == "CLEAN"
    assert run["state"] == ("FAILED" if failed else "SUCCEEDED")
    report = live_api.get(path + "/attachments/report", params=context).json()
    assert report["samples"] == (4 if index is None else 2)
    assert [s["status"] for s in report["steps"]] == [200] * report["samples"]
    assert report["failed"] == (2 if failed else 0)
    assert report["assertions"] == (4 if version == 4 else 6 if index is None else 2)

@pytest.mark.requires_worker
def test_v3_cli(live_api, unique):
    project = _expect(live_api.post(V1 + "/projects", json={"name": unique("cli")}), 201)["id"]
    env = _expect(live_api.post(f"{V1}/projects/{project}/environments", json={
        "name": unique("catalog"), "base_url": "http://sut-a:8001",
    }), 201)["id"]

    def cli(action, *args):
        result = subprocess.run(
            [sys.executable, str(FIX.parents[2] / "scripts/native-run.py"), action,
             "--url", str(live_api.base_url), "--project", project, *args],
            timeout=60, check=True, capture_output=True, text=True,
        )
        return json.loads(result.stdout)

    args = ["--environment", env, "--asset", str(FIX / "postman-v3"), "--kind", "postman",
            "--csv", str(FIX.parent / "phase5/items.csv")]
    assert [e["status"] for e in cli("preflight", *args)["entries"]] == ["READY", "READY"]
    row = cli("import", *args)
    run = ["--run", row["run_id"]]
    cli("approve", *run, "--digest", row["digest"])
    cli("start", *run)
    result = cli("wait", *run)
    assert result["cleanup"] == "CLEAN" and result["report"]["assertions"] == 6


def test_request_boundaries():
    from app.native_inputs import inspect_request

    item = postman.flatten(json.loads(source(2)))["item"][0]
    for patch in ({"header": [{"key": "Authorization", "value": "{{sku}}"}]},
                  {"header": [{"key": "X-Sku", "value": "literal"}]},
                  {"url": "{{base}}/items/{{invalid-key}}"},
                  {"body": {"mode": "raw", "raw": '{"password":"{{sku}}"}'}},
                  {"method": "GET"}):
        with pytest.raises(ValidationFailed):
            inspect_request({"request": {**item["request"], **patch}}, set(), {}, set())
    with pytest.raises(ValidationFailed):
        inspect_request(item, set(), {}, {"sku"})


def test_model_dependency_contract():
    doc = {"openapi": "3.0.0", "paths": {
        "/items/{found}": {"get": {}},
        "/preview": {"post": {"requestBody": {"content": {
            "application/json": {"example": {"sku": "{{sku}}"}}
        }}}},
    }}
    text = json.dumps(doc)
    first = {"index": 1, "case": "preview", "status": 200, "extract": {"field": "sku", "as": "found"}}
    second = {"index": 0, "case": "lookup", "status": 200}
    result = postman.compose_draft(postman.draft_input(text), [first, second])
    assert result["item"][1]["request"]["url"] == "{{base}}/items/{{found}}"
    assert "pm.collectionVariables.set" in result["item"][0]["event"][0]["script"]["exec"][1]
    for bad in ([second, first], [dict(first, extract={"field": "bad()", "as": "found"}), second]):
        with pytest.raises(ValidationFailed):
            postman.compose_draft(postman.draft_input(text), bad)
