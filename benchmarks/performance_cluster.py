"""Run real k6 partitions against the Compose synthetic SUT, with a dedicated Worker failure."""

import os
from datetime import datetime
from hashlib import sha256
from pathlib import Path

import docker
import httpx
from benchmarks.enterprise_runners import ClusterClient, unique
from benchmarks.phase2_runs import write_json
from tests.conftest import api_base_url, wait_until
from tests.integration.test_enterprise_access import (
    API,
    ENTERPRISE,
    account,
    bearer,
    grant,
    member,
    ok,
)
from tests.integration.test_plan_runs import (
    _body,
    _done,
    _order,
    _plan,
    _submit,
    _suite,
)

PERF = API + "/performance-runs"
LABEL = "jaytestpilot.performance_run"


def register(client, bootstrap, org, name, key):
    row = ok(client.post(f"{ENTERPRISE}/accounts", headers=bootstrap, json={
        "actor": unique("worker-" + name), "kind": "runner",
        "token_sha256": sha256(os.environ[key].encode()).hexdigest(),
    }), 201)
    member(client, bootstrap, org, row["id"])
    return row["id"]


class Runs:
    def __init__(self, client, project):
        self.client, self.context = client, {"project_id": project}
        self.environment = ok(client.post(f"{API}/projects/{project}/environments", json={
            "name": unique("performance"), "base_url": "http://sut-a:8001",
        }), 201)["id"]

    def prepare(self, nodes, **updates):
        scenario = {"seconds": 5, "rate": 5, "vus": 3, "p95_ms": 5000, **updates}
        row = ok(self.client.post(PERF, json={
            **self.context, "environment_id": self.environment, "node_count": nodes, "scenario": scenario,
        }), 201)
        run_id = row["id"]
        ok(self.client.post(f"{PERF}/{run_id}/approve", json={**self.context, "digest": row["digest"]}), 200)
        return run_id

    def start(self, run_id, code=202):
        return ok(self.client.post(f"{PERF}/{run_id}/start", json=self.context), code)

    def read(self, run_id):
        rows = ok(self.client.get(PERF, params=self.context), 200)["items"]
        return next(row for row in rows if row["id"] == run_id)

    def wait(self, run_id, state, cleanup="CLEAN"):
        def completed():
            row = self.read(run_id)
            return (row["state"], row["cleanup"]) == (state, cleanup)
        assert wait_until(completed, timeout=95, interval=0.5), self.read(run_id)
        path = f"{PERF}/{run_id}/summary"
        return ok(self.client.get(path, params=self.context), 200)


def inspect_active(engine, run_id):
    evidence = {}
    for i in range(2):
        name = f"jaytestpilot-{run_id}-shard-{i}"
        assert wait_until(
            lambda target=name: bool(engine.containers.list(filters={"name": "^/" + target + "$"})), timeout=15,
        )
        runner = engine.containers.get(name)
        assert runner.labels[LABEL] == f"{run_id}-shard-{i}"
        config = runner.attrs["HostConfig"]
        assert config["NanoCpus"] == 1_000_000_000 and config["Memory"] == 256 * 1024**2
        assert config["PidsLimit"] == 64 and config["ReadonlyRootfs"]
        assert all(mount["Type"] == "tmpfs" for mount in runner.attrs["Mounts"])
        assert engine.networks.get(config["NetworkMode"]).attrs["Internal"]
        evidence[name] = {"cpu_nanos": config["NanoCpus"], "memory_bytes": config["Memory"],
                          "pids": config["PidsLimit"], "internal_network": True}
    return evidence


def main():
    bootstrap = bearer(os.environ["JTP_TEST_BOOTSTRAP"])
    evidence = {}
    with httpx.Client(base_url=api_base_url(), timeout=30) as setup:
        org = ok(setup.post(f"{ENTERPRISE}/organizations", headers=bootstrap,
                            json={"name": unique("perf-pilot")}), 201)["id"]
        admin, raw = account(setup, bootstrap, unique("perf-admin"))
        member(setup, bootstrap, org, admin["id"], "admin")
        normal = register(setup, bootstrap, org, "api", "JTP_NODE_A_TOKEN")
        perf = {node: register(setup, bootstrap, org, node, f"JTP_PERF_NODE_{letter}_TOKEN")
                for node, letter in (("perf-a", "A"), ("perf-b", "B"))}
    with ClusterClient(org, bearer(raw), normal, "a") as api:
        project, item, binding = _order(api, unique, delay_ms=1200)
        for service in perf.values():
            grant(api, bearer(raw), org, project, service, "operator")
        status = f"{ENTERPRISE}/organizations/{org}/runner-status"

        def workers_online():
            report = ok(api.get(status, params={"project_id": project}), 200)
            return set(perf) <= {node["id"] for node in report["nodes"] if node["online"]}
        assert wait_until(workers_online, timeout=30, interval=0.5)
        runs = Runs(api, project)
        suite = _suite(api, project, "Independent API quota", item)
        plan = _plan(api, project, "Independent API quota", suite)

        single = runs.prepare(1)
        runs.start(single)
        evidence["named_single"] = runs.wait(single, "SUCCEEDED")
        assert len(evidence["named_single"]["shards"]) == 1

        baseline, current = runs.prepare(2), runs.prepare(2)
        for key, run_id in (("baseline", baseline), ("current", current)):
            runs.start(run_id)
            evidence[key] = result = runs.wait(run_id, "SUCCEEDED")
            parts = result["shards"]
            assert [(part["node_id"], part["rate"], part["vus"]) for part in parts] == [
                ("perf-a", 3, 2), ("perf-b", 2, 1),
            ]
            assert result["aggregate"]["complete"] and result["aggregate"]["failed_requests"] == 0
            assert result["aggregate"]["requests"] == sum(part["result"]["metrics"]["requests"] for part in parts)
            assert all(len(part["result"]["summary_sha256"]) == 64 for part in parts)
            assert max(datetime.fromisoformat(part["started_at"]) for part in parts) < min(
                datetime.fromisoformat(part["finished_at"]) for part in parts
            )
        evidence["comparison"] = ok(api.get(f"{PERF}/{current}/comparison",
            params={**runs.context, "baseline_id": baseline}), 200)

        failure = runs.prepare(2, expected_status=404)
        runs.start(failure)
        evidence["threshold_failure"] = result = runs.wait(failure, "FAILED")
        assert result["reason"] == "THRESHOLD_FAILED"
        assert result["aggregate"]["failed_requests"] == result["aggregate"]["requests"] > 0
        assert all(part["result"]["exit_code"] == 99 for part in result["shards"])

        engine = docker.from_env()
        try:
            cancellable = runs.prepare(2, seconds=40)
            runs.start(cancellable)
            evidence["limits"] = inspect_active(engine, cancellable)
            runs.start(runs.prepare(1), 409)
            plan_run = _submit(api, _body(project, plan, binding))["task_id"]
            done = _done(api, project, plan_run, "SUCCEEDED")
            assert done["items"][0]["attempts"][0]["runner_node_id"] == "a"
            assert runs.read(cancellable)["state"] == "RUNNING"
            evidence["api_during_performance"] = {"plan_run_id": plan_run, "state": "SUCCEEDED", "node": "a"}
            ok(api.post(f"{PERF}/{cancellable}/cancel", json=runs.context), 200)
            evidence["cancel"] = runs.wait(cancellable, "CANCELLED")

            lost = runs.prepare(2, seconds=24)
            runs.start(lost)
            inspect_active(engine, lost)
            namespace = os.environ["JTP_P7_COMPOSE_NAME"]
            worker = engine.containers.get(f"{namespace}-worker-perf-a-1")
            assert namespace.startswith("p4-07-")
            assert worker.labels["com.docker.compose.project"] == namespace
            assert worker.labels["com.docker.compose.service"] == "worker-perf-a"
            worker.stop(timeout=0)
            try:
                evidence["lost_worker"] = result = runs.wait(lost, "FAILED", "ERROR")
                assert result["reason"] == "RUNNER_LOST"
                assert result["shards"][0]["cleanup"] == "ERROR"
                assert not result["aggregate"]["complete"]
            finally:
                worker.start()
            evidence["recovered_cleanup"] = result = runs.wait(lost, "FAILED")
            assert result["reason"] == "RUNNER_LOST" and result["shards"][0]["cleanup"] == "CLEAN"
            assert not any(runner.labels.get(LABEL, "").startswith(lost) for runner in engine.containers.list(all=True))

            # No dedicated node remains to run the lease check. The general
            # Worker must record loss without taking over either container.
            assert wait_until(workers_online, timeout=45)
            outage = runs.prepare(2, seconds=30)
            runs.start(outage)
            inspect_active(engine, outage)
            pool = [worker, engine.containers.get(f"{namespace}-worker-perf-b-1")]
            for node, suffix in zip(pool, ("a", "b"), strict=True):
                assert node.labels["com.docker.compose.project"] == namespace
                assert node.labels["com.docker.compose.service"] == f"worker-perf-{suffix}"
            try:
                for node in pool:
                    node.stop(timeout=0)
                result = evidence["pool_lost"] = runs.wait(outage, "FAILED", "ERROR")
                assert result["reason"] == "RUNNER_LOST"
                assert all(s["cleanup"] == "ERROR" and s["result"]["reason"] == "RUNNER_LOST"
                           for s in result["shards"])
                assert not result["aggregate"]["complete"]
            finally:
                for node in pool:
                    node.start()
            result = evidence["pool_recovered"] = runs.wait(outage, "FAILED")
            assert result["reason"] == "RUNNER_LOST"
            assert [s["node_id"] for s in result["shards"]] == ["perf-a", "perf-b"]
            assert all(s["cleanup"] == "CLEAN" for s in result["shards"])
            assert not any(c.labels.get(LABEL, "").startswith(outage) for c in engine.containers.list(all=True))
        finally:
            engine.close()
        write_json(Path(os.environ["JTP_P7_EVIDENCE"]), evidence)


if __name__ == "__main__":
    main()
