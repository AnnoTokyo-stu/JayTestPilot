"""Run only with the isolated P6-14 fixture override."""
import json
from pathlib import Path

import pytest
from tests.conftest import wait_until
from tests.integration.test_web_assets import (
    PRD,
    V1,
    _case_review,
    _environment,
    _expect,
    _import,
    _make_script,
    _project,
    _result,
    _review_script,
    _snapshot,
    _submit,
)


@pytest.mark.parametrize("site", ["books", "parking"])
def test_locator_roundtrip(live_api, unique, site):
    client = live_api
    out = Path("/output")

    def layout(mode):
        (out / "layout").write_text(site + " " + mode)

    layout("original")
    project = _project(client, unique)
    params = {"project_id": project}
    env = _environment(client, project)
    doc = _import(client, project, "login.md", "md", PRD)
    case = doc["requirements"][1]["cases"][0]
    _case_review(client, params, case, "APPROVED")
    page = _snapshot(client, project, env)
    script = _make_script(client, project, page, case)
    _review_script(client, params, script)

    def post(asset, path, body, code):
        return _expect(client.post(f"{V1}/web-scripts/{asset['id']}/{path}", params=params, json=body), code)

    def check(asset, mode, status, baseline=None):
        layout(mode)
        body = {"target": "submit", "scope": "#login-form", "baseline_id": baseline}
        ref = post(asset, "locator-checks", body, 202)

        def read():
            return _expect(client.get(f"{V1}/page-snapshots/{ref['id']}", params=params), 200)

        assert wait_until(lambda: read()["status"] in ("SUCCEEDED", "FAILED", "TIMEOUT"), timeout=60)
        row = read()
        detail = row["locator_result"]
        print(site, mode, row["status"], detail, flush=True)
        assert detail and detail["status"] == status
        (out / f"{site}-{mode}-{ref['id']}.json").write_text(json.dumps(row))
        if status == "BLOCKED":
            assert detail["control_count"] == (2 if mode == "duplicate" else 0)
            post(asset, "locator-repairs", {"check_id": row["id"], "confirmed": True, "candidate": "id"}, 409)
        else:
            assert detail["preview"]["role"] == "button" and detail["preview"]["ancestors"]
        return row["id"]

    def repair(asset, ref):
        body = {"check_id": ref, "candidate": "id"}
        response = client.post(f"{V1}/web-scripts/{asset['id']}/locator-repairs", params=params, json=body)
        assert response.status_code in (400, 422)
        draft = post(asset, "locator-repairs", dict(body, confirmed=True), 201)
        assert draft["approval_status"] == "PENDING_REVIEW"
        assert draft["ir"]["case_source"] == script["ir"]["case_source"]
        _submit(client, params, draft, unique("blocked"), code=409)
        _review_script(client, params, draft)
        task = _submit(client, params, draft, unique("approved"))
        result = _result(client, task["task_id"], project, "SUCCEEDED")
        assert result["steps"][-1]["key"] == "rejected"
        return draft

    baseline = check(script, "original", "HEALTHY")
    check(script, "missing", "BLOCKED", baseline)
    check(script, "duplicate", "BLOCKED", baseline)
    first = check(script, "changed", "REPAIRABLE", baseline)
    current = check(script, "changed", "REPAIRABLE", baseline)
    post(script, "locator-repairs", {"check_id": first, "candidate": "id", "confirmed": True}, 409)
    revised = repair(script, current)
    restored = repair(revised, check(revised, "original", "REPAIRABLE"))
    assert restored["ir"]["locators"]["submit"]["value"] == "#loginButton"
    (out / "context.json").write_text(json.dumps(dict(project=project, env=env, script=restored["id"])))
