"""Recompute load results from each engine's recorded samples."""

import json
import math

import pytest

from tests.conftest import wait_until
from tests.integration.test_performance import PATH


@pytest.mark.parametrize("engine", ["generic", "locust", "jmeter", "k6"])
def test_engine_metrics_and_thresholds(live_api, unique, engine):
    client = live_api
    project = client.post("/api/v1/projects", json={"name": unique("load")}).json()["id"]
    context = {"project_id": project}
    if not client.get(PATH, params=context).json()["enabled"]:
        pytest.skip("Performance preview disabled")
    env = client.post(f"/api/v1/projects/{project}/environments", json={
        "name": unique("load"), "base_url": "http://sut-a:8001",
    }).json()["id"]
    base = {"seconds": 3, "rate": 2, "p95_ms": 5000, "engine": engine}
    if engine == "generic":
        base["script"] = ["/openapi.json", "/items/alpha"]

    def create(scenario):
        return client.post(PATH, json={**context, "environment_id": env, "scenario": scenario})

    assert create({**base, "rate": 11}).status_code == 400
    assert create({**base, "script": ["https://example.test"]}).status_code == 400
    previous = None
    for expected in (200, 200, 404):
        row = create({**base, "expected_status": expected}).json()
        uri = f"{PATH}/{row['id']}"
        assert client.post(uri + "/start", json=context).status_code == 409
        approval = client.post(uri + "/approve", json={**context, "digest": row["digest"]})
        assert approval.status_code == 200
        assert client.post(uri + "/start", json=context).status_code == 202
        assert wait_until(lambda path=uri: client.get(
            path + "/summary", params=context,
        ).status_code == 200, timeout=40)
        result = client.get(uri + "/summary", params=context).json()
        print("PERF_EVIDENCE", json.dumps([row["id"], engine, expected, result]))
        current = next(r for r in client.get(PATH, params=context).json()["items"] if r["id"] == row["id"])
        assert current["cleanup"] == "CLEAN"
        assert current["state"] == ("SUCCEEDED" if expected == 200 else "FAILED"), result
        assert result["reason"] == ("PASSED" if expected == 200 else "THRESHOLD_FAILED")
        assert ("error_rate" in result["alerts"]) == (expected == 404)
        points, metrics = result["samples"], result["metrics"]
        count = len(points)
        assert 0 < count <= 6 and metrics["requests"] == count
        elapsed = sorted(ms for _, ms, _ in points)
        errors = sum(code != expected for _, _, code in points)
        assert errors == metrics["failed_requests"]
        assert metrics["error_rate"] == errors / count
        span = max(t for t, _, _ in points) - min(t - ms for t, ms, _ in points)
        assert metrics["requests_per_second"] == pytest.approx(count / max(span / 1000, 3))
        for p in (95, 99):
            assert metrics[f"p{p}_ms"] == elapsed[math.ceil(count * p / 100) - 1]
        curve = [v for v in result["resources"] if "db_ping_ms" in v]
        assert len(curve) >= 2 and any(v["runner_memory_bytes"] for v in curve)
        assert all(v["queued_runs"] >= 0 and v["active_tasks"] >= 0 for v in curve)
        if previous and expected == 200:
            comparison = client.get(uri + "/comparison", params={**context, "baseline_id": previous})
            assert comparison.status_code == 200
            assert "p99_ms" in comparison.json()["metrics"]
        previous = row["id"]
