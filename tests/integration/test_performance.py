import pytest

from tests.conftest import wait_until

PATH = "/api/v1/performance-runs"


def test_real_performance_preview_pass_failure_cancel_and_approval(live_api, unique):
    client = live_api
    project = client.post("/api/v1/projects", json={"name": unique("perf")}).json()["id"]
    context = {"project_id": project}
    if not client.get(PATH, params=context).json()["enabled"]:
        pytest.skip("The deployment has not enabled the synthetic performance preview")
    env = client.post(f"/api/v1/projects/{project}/environments", json={
        "name": unique("synthetic"), "base_url": "http://sut-a:8001",
    }).json()["id"]
    rejected = client.post(f"/api/v1/projects/{project}/environments", json={
        "name": unique("external"), "base_url": "https://example.test",
    }).json()["id"]

    def request_run(scenario, environment=env):
        return client.post(PATH, json={**context, "environment_id": environment, "scenario": scenario})

    assert request_run({"vus": 6}).status_code == 400
    assert request_run({}, rejected).status_code == 403
    base = {"seconds": 2, "rate": 2, "p95_ms": 5000}
    for expected, state in ((200, "SUCCEEDED"), (404, "FAILED")):
        created = request_run({**base, "expected_status": expected})
        assert created.status_code == 201, created.text
        row = created.json()
        run_uri = f"{PATH}/{row['id']}"
        assert client.post(run_uri + "/start", json=context).status_code == 409
        approved = client.post(run_uri + "/approve", json={**context, "digest": row["digest"]})
        assert approved.status_code == 200, approved.text
        assert client.post(run_uri + "/start", json=context).status_code == 202

        def completed(uri=run_uri):
            response = client.get(uri + "/summary", params=context)
            return response.status_code == 200

        assert wait_until(completed, timeout=30)
        current = next(item for item in client.get(PATH, params=context).json()["items"]
                       if item["id"] == row["id"])
        assert current["state"] == state, current
        assert current["cleanup"] == "CLEAN"
        assert current["result"]["metrics"]["requests"] > 0
        assert bool(current["result"]["exit_code"]) == (expected == 404)

    row = request_run({**base, "seconds": 30}).json()
    run_uri = f"{PATH}/{row['id']}"
    assert client.post(run_uri + "/approve", json={**context, "digest": row["digest"]}).status_code == 200
    assert client.post(run_uri + "/start", json=context).status_code == 202

    def current_run():
        return next(item for item in client.get(PATH, params=context).json()["items"] if item["id"] == row["id"])

    assert wait_until(lambda: current_run()["state"] == "RUNNING", timeout=12)
    assert client.post(run_uri + "/cancel", json=context).status_code == 200
    assert wait_until(lambda: current_run()["state"] == "CANCELLED", timeout=12)
    assert current_run()["cleanup"] == "CLEAN"

    other = client.post("/api/v1/projects", json={"name": unique("other")}).json()["id"]
    assert client.get(run_uri + "/summary", params={"project_id": other}).status_code == 403
    stale = request_run(base).json()
    changed = client.patch(f"/api/v1/environments/{env}", params=context,
                           json={"variables": {"revision": "two"}})
    assert changed.status_code == 200
    assert client.post(f"{PATH}/{stale['id']}/approve",
                       json={**context, "digest": stale["digest"]}).status_code == 409
