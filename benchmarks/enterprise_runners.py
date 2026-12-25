"""Exercise two separate Celery workers against isolated API and Web fixtures."""

import os
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import httpx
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
    _web_cases,
)


def unique(prefix):
    return f"{prefix}-{uuid4().hex[:10]}"


class ClusterClient(httpx.Client):
    def __init__(self, org, admin, runner, node):
        super().__init__(base_url=api_base_url(), headers=admin, timeout=30.0)
        self.org, self.admin, self.runner, self.node = org, admin, runner, node

    def request(self, method, url, **kwargs):
        if method == "POST" and url == API + "/projects":
            kwargs["json"] = {**kwargs["json"], "organization_id": self.org}
            response = super().request(method, url, **kwargs)
            project = ok(response, 201)["id"]
            grant(self, self.admin, self.org, project, self.runner, "operator")
            self.wait_for_worker(project)
            return response
        return super().request(method, url, **kwargs)

    def wait_for_worker(self, project):
        path = f"{ENTERPRISE}/organizations/{self.org}/runner-status"

        def registered():
            status = ok(self.get(path, params={"project_id": project}), 200)
            return any(node["id"] == self.node and node["online"] for node in status["nodes"])

        assert wait_until(registered, timeout=45), (self.node, project)


def main():
    bootstrap = bearer(os.environ["JTP_TEST_BOOTSTRAP"])
    with httpx.Client(base_url=api_base_url(), timeout=30) as setup:
        org = ok(setup.post(f"{ENTERPRISE}/organizations", headers=bootstrap,
                            json={"name": unique("runner-pilot")}), 201)["id"]
        admin, raw = account(setup, bootstrap, unique("administrator"))
        member(setup, bootstrap, org, admin["id"], "admin")
        runners = {}
        for name in ("a", "b"):
            digest = sha256(os.environ[f"JTP_NODE_{name.upper()}_TOKEN"].encode()).hexdigest()
            row = ok(setup.post(f"{ENTERPRISE}/accounts", headers=bootstrap, json={
                "actor": unique("runner-"+name), "kind": "runner", "token_sha256": digest,
            }), 201)
            member(setup, bootstrap, org, row["id"])
            runners[name] = row["id"]

    with (ClusterClient(org, bearer(raw), runners["a"], "a") as api,
          ClusterClient(org, bearer(raw), runners["b"], "b") as web):
        api_project, item, binding = _order(api, unique, delay_ms=1800)
        api_suite = _suite(api, api_project, "Order API", item)
        api_plan = _plan(api, api_project, "API node", api_suite)

        web_project = ok(web.post(f"{API}/projects", json={"name": unique("cluster-web")}), 201)["id"]
        ((item, web_binding),) = _web_cases(web, web_project, selected=(1,))
        web_suite = _suite(web, web_project, "Web login", item)
        web_plan = _plan(web, web_project, "Web node", web_suite)

        work = [(api, api_project, api_plan, binding, "a"), (web, web_project, web_plan, web_binding, "b")]

        def run(entry):
            client, project, plan, artifact, node = entry
            body = _body(project, plan, artifact)
            key = unique("cluster-plan")
            run_id = _submit(client, body, key=key)["task_id"]
            assert _submit(client, body, key=key, code=200)["task_id"] == run_id
            final = _done(client, project, run_id, "SUCCEEDED")
            attempts = final["items"][0]["attempts"]
            assert len(attempts) == 1 and attempts[0]["runner_node_id"] == node
            assert attempts[0]["cleanup_status"] == "CLEANED"
            return {"plan_run_id": run_id, "node": node, **attempts[0]}

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(run, work))
        assert max(row["started_at"] for row in results) < min(row["finished_at"] for row in results)
        write_json(Path(os.environ["JTP_CLUSTER_EVIDENCE"]), {"runs": results, "overlapped": True})


if __name__ == "__main__":
    main()
