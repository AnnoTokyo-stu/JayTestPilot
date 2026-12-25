"""Create a dedicated quality-report project and verifiable UI evidence inputs."""

import argparse
import json
from datetime import datetime, time, timedelta
from pathlib import Path
from uuid import uuid4

import httpx
from tests.integration.test_api_runner import _result
from tests.integration.test_flow_preflight import _project
from tests.integration.test_quality_trends import (
    ROOT,
    capture_coverage,
    fixture_flow,
    prepare_snapshot,
    terminal,
)
from tests.integration.test_web_assets import (
    PRD,
    V1,
    _case_review,
    _environment,
    _expect,
    _import,
    _make_script,
    _review_script,
    _submit,
)

from app.core.ids import new_id
from app.db import get_sessionmaker, utcnow
from app.quality_trends import REPORT_ZONE


def seed(client, evaluations):
    name = "质量趋势验收-" + uuid4().hex[:6]
    project = _project(client, lambda _: name)
    env = _environment(client, project)
    scope = {"project_id": project}
    coverage = capture_coverage(client, project, env)
    wrong = PRD.replace('"quantity":1', '"quantity":2', 1).replace("数量为 1", "数量为 2", 1)
    document = _import(client, project, "已知失败的购物车用例", "md", wrong)
    case = document["requirements"][0]["cases"][0]
    assert case["data"]["quantity"] == 2
    _case_review(client, scope, case, "APPROVED")
    script = _make_script(client, project, {"id": coverage["script"]["page_snapshot_id"]}, case)
    _review_script(client, scope, script)
    task = _submit(client, scope, script, new_id("quality"))
    failure = _result(client, task["task_id"], project, "FAILED")
    assert failure["reason_code"] == "UI_ASSERTION_FAILED" and failure["steps"][-1]["key"] == "cart"
    assert {item["kind"] for item in failure["attachments"]} == {"SCREENSHOT", "PLAYWRIGHT_TRACE"}

    today = utcnow().astimezone(REPORT_ZONE).date()
    noon = datetime.combine(today, time(12), REPORT_ZONE)
    start = today - timedelta(days=5)
    cases = (
        (5, "SUCCEEDED", 1, None), (5, "SUCCEEDED", 1, None), (5, "FAILED", 1, "ASSERTION_FAILED"),
        (4, "SUCCEEDED", 1, None), (4, "TIMEOUT", 1, "RUNNER_TIMEOUT"),
        (2, "SUCCEEDED", 2, None), (2, "SUCCEEDED", 1, None), (2, "CANCELLED", 0, None),
        (1, "SUCCEEDED", 1, None), (1, "FAILED", 1, "ASSERTION_FAILED"),
    )
    with get_sessionmaker()() as session:
        snapshot = prepare_snapshot(session, project, env)
        flow = fixture_flow(session, project)
        for days, status, attempts, reason in cases:
            terminal(session, project, env, snapshot, noon - timedelta(days=days), status,
                     count=attempts, reason=reason, flow=flow)
        session.commit()

    for path in evaluations:
        body = json.loads(path.read_text(encoding="utf-8-sig"))
        _expect(client.post(f"{V1}/agent-evaluations", params=scope, json=body), 201)
    params = {**scope, "start": str(start), "end": str(today)}
    report = _expect(client.get(ROOT, params=params), 200)
    assert report["total"] == {
        "total": 12, "passed": 7, "failed": 3, "timeout": 1, "cancelled": 1,
        "retries": 1, "eligible": 11, "pass_rate": 7 / 11,
    }
    assert [item["regressed"] for item in report["evaluations"]] == [0, 3, 0]
    assert [item["comparable"] for item in report["evaluations"]] == [18, 18, 18]
    assert report["periods"][2]["pass_rate"] is None
    assert len(report["coverage"]["snapshots"]) == 4
    assert report["stability"]["comparable"] == report["stability"]["inconsistent"] == 1
    empty = _project(client, lambda _: "质量趋势空项目-" + uuid4().hex[:6])
    return {
        "project_name": name, "project": project, "empty_project": empty, "date_start": str(start),
        "date_end": str(today), "coverage": {key: item["id"] for key, item in coverage.items()
                                            if key in {"before", "reviewed", "approved", "after"}},
        "requirement": coverage["requirement"], "passed_run": coverage["passed_run"],
        "failed_run": failure["run_id"], "report": report,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("evaluations", nargs=3, type=Path, metavar="EVALUATION")
    args = parser.parse_args()
    with httpx.Client(base_url="http://api:8000", trust_env=False, timeout=35) as client:
        result = seed(client, args.evaluations)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(result["project_name"], result["project"], flush=True)


if __name__ == "__main__":
    main()
