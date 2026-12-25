import json
import sys
from uuid import uuid4

import httpx

from tests.integration import test_api_runner as a
from tests.integration import test_web_assets as w

x = json.load(sys.stdin)


def client(k):
    return httpx.Client(
        base_url="http://api:8000",
        timeout=45,
        headers={"Authorization": "Bearer " + x[k]},
    )


def unique(n):
    return n + uuid4().hex[:9]


admin = client("source")
op = client("operator")
rev = client("reviewer")


def prepare():
    p, r = a.approved_order(admin, unique, pause=True)
    q = w._project(admin, unique)
    envs = [w._environment(admin, q, name="web" + str(j)) for j in range(3)]
    assert r["status"] == "PASSED"
    return {
        "projects": [p, q],
        "envs": envs,
        "order": {"project_id": p, "preflight_id": r["id"], "digest": r["digest"]},
    }


def order():
    data = x["order"]
    p = data["project_id"]
    r = admin.get(
        "/api/v1/preflight-runs/" + data["preflight_id"], params={"project_id": p}
    ).json()
    assert a._review(rev, p, r).status_code == 200
    task = w._expect(a._start(op, data), 202)
    result = a._result(op, task["task_id"], p, "SUCCEEDED")
    return {
        "order": data,
        "run": result["run_id"],
        "task": task["task_id"],
        "status": result["status"],
    }


def web():
    p = x["projects"][1]
    params = {"project_id": p}
    doc = w._import(op, p, unique("cart") + ".md", "md", w.PRD)
    case = doc["requirements"][0]["cases"][0]
    page = w._snapshot(op, p, x["envs"][0])
    counts = page["detail"]["candidates"]
    assert all(counts[k]["verified"] for k in ["email", "password", "submit"])
    w._case_review(rev, params, case, "APPROVED")
    rows = []
    for quantity, status in [(2, "FAILED"), (1, "SUCCEEDED")]:
        case = w._expect(
            op.patch(
                "/api/v1/test-case-versions/" + case["id"],
                params=params,
                json={
                    "title": case["title"],
                    "scenario": "CART",
                    "steps": case["steps"],
                    "expected": "quantity " + str(quantity),
                    "data": {**case["data"], "quantity": quantity},
                },
            ),
            201,
        )
        w._case_review(rev, params, case, "APPROVED")
        script = w._make_script(op, p, page, case)
        assert w._review_script(rev, params, script)["approval_status"] == "APPROVED"
        task = w._submit(op, params, script, unique("test"))
        result = a._result(op, task["task_id"], p, status)
        rows.append(
            {
                "project": p,
                "run": result["run_id"],
                "task": task["task_id"],
                "status": status,
                "digest": script["digest"],
                "reason": result["reason_code"],
                "case": case["id"],
                "doc": doc["id"],
                "requirement": doc["requirements"][0]["id"],
                "snapshot": page["id"],
                "verified": True,
            }
        )
    return rows


def plan():
    from tests.integration import test_plan_runs as t

    p, item, binding = t._order(admin, unique)
    suite = t._suite(admin, p, unique("suite"), item)
    src = t._plan(admin, p, unique("plan"), suite)
    return {**t._body(p, src, binding), "idempotency_key": uuid4().hex}


print(
    json.dumps(
        {"prepare": prepare, "order": order, "web": web, "plan": plan}[sys.argv[1]]()
    )
)
