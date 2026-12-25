"""Check approval-bound reservations and separate performance capacity in PostgreSQL."""

import pytest

from app.core.config import get_settings
from app.db import get_sessionmaker, utcnow
from app.models import AgentTask, PerformanceRun, RunnerNode
from app.workers import nodes, perf_cluster
from tests.integration.test_enterprise_access import (
    API,
    account,
    enterprise_fixture,  # noqa: F401
    ok,
    setup_org,
)

PATH = API + "/performance-runs"


@pytest.mark.requires_db
def test_approved_rate_and_worker_slots_are_reserved_once(enterprise, monkeypatch):
    client, bootstrap, settings, unique = enterprise
    settings.setenv("JayTestPilot_PERF_ENABLED", "true")
    get_settings.cache_clear()
    label = unique("perf-slots")
    _, admin, projects = setup_org(client, bootstrap, label, label)
    dispatched = []
    monkeypatch.setattr(perf_cluster, "dispatch", lambda shard: dispatched.append((shard.rate, shard.vus)))
    runner, _ = account(client, bootstrap, label + "-worker", "runner")
    with get_sessionmaker()() as session:
        for index in range(3):
            session.add(RunnerNode(
                id=f"{label}-{index}", actor_id=runner["id"], project_ids=projects, last_seen=utcnow(),
                resources={"performance_only": index < 2, "performance_enabled": index < 2},
            ))
        session.commit()

    def draft(project):
        env = ok(client.post(f"{API}/projects/{project}/environments", headers=admin, json={
            "name": unique("env"), "base_url": "http://sut-a:8001",
        }), 201)["id"]
        payload = {"project_id": project, "environment_id": env, "node_count": 2,
                   "scenario": {"rate": 5, "vus": 3}}
        assert client.post(PATH, headers=admin, json={**payload, "scenario": {"rate": 1}}).status_code == 409
        row = ok(client.post(PATH, headers=admin, json=payload), 201)
        url = f"{PATH}/{row['id']}"
        ok(client.post(url + "/approve", headers=admin,
                       json={"project_id": project, "digest": row["digest"]}), 200)
        return url, row["id"]

    first, run_id = draft(projects[0])
    second, _ = draft(projects[1])
    for _ in range(2):
        ok(client.post(first + "/start", headers=admin, json={"project_id": projects[0]}), 202)
    assert dispatched == [(3, 2), (2, 1)]
    assert client.post(second + "/start", headers=admin, json={"project_id": projects[1]}).status_code == 409

    with get_sessionmaker()() as session:
        ordinary = AgentTask(project_id=projects[0], status="QUEUED")
        assert nodes.delivery_queue(ordinary) == nodes.queue(f"{label}-2")
        assert len(perf_cluster.parts(session, run_id)) == 2

    row = ok(client.post(first + "/cancel", headers=admin, json={"project_id": projects[0]}), 200)
    assert row["state"] == "CANCELLED" and row["cleanup"] == "NOT_STARTED"
    assert row["result"]["aggregate"]["complete"] is False
    assert all(part["result"]["reason"] == "CANCELLED" for part in row["result"]["shards"])
    ok(client.post(second + "/start", headers=admin, json={"project_id": projects[1]}), 202)
    with get_sessionmaker()() as session:
        assert session.get(PerformanceRun, run_id).state == "CANCELLED"
