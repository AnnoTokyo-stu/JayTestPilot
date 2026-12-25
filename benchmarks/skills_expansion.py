"""Verify three published Skills through the real Harness and project evidence."""

import argparse
import json
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4

from phase2_harness import assistant_output, harness_command, web_session, write_json


def prepare(client):
    from locator_maintenance import Acceptance
    from tests.integration.test_flow_preflight import _create, _preflight, _prepare
    from tests.integration.test_plan_runs import _web_cases
    from tests.integration.test_skills import action, publish
    from tests.integration.test_web_assets import PRD, V1, _expect, _import

    project, environment, draft = _prepare(client, lambda name: f"skills-{name}-{uuid4().hex[:8]}")
    scope = {"project_id": project}
    preflight = _preflight(client, project, environment, _create(client, draft))
    document = _import(client, project, "Skill design sample", "md", PRD)
    requirement = document["requirements"][0]
    case = requirement["cases"][0]["id"]
    _expect(
        client.post(f"{V1}/requirements/{requirement['id']}/review", params=scope, json={}), 200
    )
    ((_, login),) = _web_cases(client, project, selected=(1,))
    bench = Acceptance(client, {"project": project}, Path("/tmp"), None)
    snapshot = bench.post(
        f"web-scripts/{login['artifact_id']}/locator-checks", {"target": "email"}, 202
    )
    snapshot = bench.done(f"page-snapshots/{snapshot['id']}")
    assert snapshot["locator_result"]["status"] == "HEALTHY", snapshot
    fixtures = (
        ("TEST_DESIGN", "test-design", case, "get_prd_trace", "document_id", document["id"]),
        (
            "LOCATOR_ANALYSIS",
            "locator-analysis",
            snapshot["id"],
            "get_page_snapshot",
            "snapshot_id",
            snapshot["id"],
        ),
        (
            "API_TESTING",
            "api-testing",
            preflight["id"],
            "get_preflight_status",
            "preflight_id",
            preflight["id"],
        ),
    )
    templates = {
        item["kind"]: item["checks"]
        for item in _expect(client.get(f"{V1}/skills/templates"), 200)["items"]
    }
    cases = []
    for kind, key, target, tool, field, evidence in fixtures:
        checks = [entry["id"] for entry in templates[kind]]
        version = _expect(
            client.post(
                f"{V1}/skills/versions",
                json=scope
                | {
                    "key": key,
                    "kind": kind,
                    "title": key,
                    "checks": checks,
                },
            ),
            201,
        )
        assert action(client, project, version, "validate")["validation"]["passed"]
        publish(client, project, version)
        negative = action(
            client, project, version, "uses", {"target_id": target, "draft_checks": checks[:-1]}
        )
        assert not negative["result"]["passed"], negative
        cases.append(
            {
                "key": key,
                "target": target,
                "version": version["id"],
                "checks": checks,
                "evidence_tool": tool,
                "evidence_request": scope | {field: evidence},
                "negative": negative,
            }
        )
    return scope | {"cases": cases}


def verified_answer(evidence, expected):
    assert evidence["reason"] == "idle", evidence["reason"]
    blocks = [block for message in evidence["messages"] for block in message["content"]]
    calls = [block for block in blocks if block["type"] == "tool-call"]
    actual = {
        block["name"].removeprefix("mcp__jaytestpilot__"): json.loads(block["arguments"])
        if isinstance(block["arguments"], str)
        else block["arguments"]
        for block in calls
    }
    assert len(calls) == len(expected) and actual == expected, actual
    for block in reversed(blocks):
        if block["type"] == "text" and "{" in block["text"]:
            return json.JSONDecoder().raw_decode(block["text"][block["text"].index("{") :])[0]
    raise ValueError("No JSON checklist emitted by Harness")


def apply_harness(api, output, seed):
    root = Path(__file__).resolve().parents[1]
    opener = build_opener(ProxyHandler({}))
    scope = {"project_id": seed["project_id"]}
    results = []
    with web_session(harness_command(), root, output) as (call, workspace):
        for case in seed["cases"]:
            expected = {
                "get_project_skill": scope | {"key": case["key"]},
                case["evidence_tool"]: case["evidence_request"],
            }
            prompt = (
                "Synthetic test acceptance. Call each named JayTestPilot MCP tool once with the exact arguments: "
                f"{json.dumps(expected)}. Use no other tools. Read both results. For target {case['target']} return "
                "one JSON object with skill_version_id from the published rule, target_id, and draft_checks "
                "as the array of exact required checklist IDs from the Skill in their original order."
            )
            session = call("session/create", cwd=str(workspace))["sessionId"]
            call(
                "session/selectModel",
                sessionId=session,
                provider="deepseek-account",
                model="deepseek-flash",
            )
            call(
                "session/prompt",
                sessionId=session,
                requestId=uuid4().hex,
                mode="queue",
                content=[{"type": "text", "text": prompt}],
            )
            evidence = assistant_output(call("session/wait", sessionId=session, timeoutMs=75_000))
            write_json(output / f"{case['key']}-harness.json", evidence)
            answer = verified_answer(evidence, expected)
            version = answer.pop("skill_version_id")
            assert version == case["version"] and answer == {
                "target_id": case["target"],
                "draft_checks": case["checks"],
            }, answer
            path = f"{api}/api/v1/skills/versions/{version}/uses?{urlencode(scope)}"
            request = Request(
                path, data=json.dumps(answer).encode(), headers={"Content-Type": "application/json"}
            )
            with opener.open(request, timeout=15) as response:
                usage = json.load(response)
            assert usage["result"]["passed"] and usage["skill_version_id"] == version, usage
            results.append(usage)
            write_json(output / "verified.json", results)
            print(case["key"], "PASS", usage["id"], flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "harness"))
    parser.add_argument("--api", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if args.mode == "prepare":
        import httpx

        with httpx.Client(base_url=args.api, trust_env=False, timeout=20) as client:
            write_json(output / "seed.json", prepare(client))
    else:
        seed = json.loads((output / "seed.json").read_text(encoding="utf-8"))
        apply_harness(args.api, output, seed)


if __name__ == "__main__":
    main()
