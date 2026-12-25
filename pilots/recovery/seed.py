"""Run the repository's synthetic business fixtures from its test image."""

import json
import sys
from uuid import uuid4

import httpx

from tests.integration import test_api_runner as api
from tests.integration import test_web_assets as web


def seed():
    token = sys.stdin.readline().strip()

    def unique(name):
        return name + "-" + uuid4().hex[:10]

    with httpx.Client(
        base_url="http://api:8000",
        headers={"Authorization": "Bearer " + token},
        timeout=35,
        trust_env=False,
    ) as client:
        order = api.approved_order(client, unique)
        task = web._expect(api._start(client, order), 202)
        result = api._result(client, task["task_id"], order["project_id"], "SUCCEEDED")
        assert [r["http_status"] for r in result["steps"]] == [
            200,
            201,
            200,
            200,
            409,
            200,
            200,
        ]
        assert result["evidence_status"] == "COMPLETE"
        print(json.dumps({"order": order, "run": result["run_id"]}), flush=True)
        project = web._project(client, unique)
        params = {"project_id": project}
        env = web._environment(client, project)
        doc = web._import(client, project, "cart.md", "md", web.PRD)
        case = doc["requirements"][0]["cases"][0]
        page = web._snapshot(client, project, env)
        web._case_review(client, params, case, "APPROVED")
        wrong = web._expect(
            client.patch(
                "/api/v1/test-case-versions/" + case["id"],
                params=params,
                json={
                    "title": case["title"],
                    "scenario": "CART",
                    "steps": case["steps"],
                    "expected": "故意要求购物车数量为 2",
                    "data": {**case["data"], "quantity": 2},
                },
            ),
            201,
        )
        web._case_review(client, params, wrong, "APPROVED")
        script = web._make_script(client, project, page, wrong)
        web._review_script(client, params, script)
        task = web._submit(client, params, script, "dr-" + uuid4().hex)
        failure = api._result(client, task["task_id"], project, "FAILED")
        assert (
            failure["reason_code"] == "UI_ASSERTION_FAILED"
            and failure["evidence_status"] == "COMPLETE"
        )
        assert {a["kind"] for a in failure["attachments"]} == {
            "SCREENSHOT",
            "PLAYWRIGHT_TRACE",
        }
        print(
            json.dumps(
                {
                    "project": project,
                    "run": failure["run_id"],
                    "digest": script["digest"],
                    "reason": failure["reason_code"],
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    seed()
