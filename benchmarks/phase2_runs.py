"""Run the fixed API and browser benchmark using the product's live test helpers."""

import json
import os
from hashlib import sha256
from pathlib import Path
from time import monotonic
from uuid import uuid4

import httpx
from tests.integration.test_flow_preflight import _project
from tests.integration.test_plan_runs import (
    V1,
    _done,
    _expect,
    _order,
    _submit,
    _web_cases,
)

from app.flow_compile import canonical


def write_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def download(client, url, project, digest, path):
    response = client.get(url, params={"project_id": project})
    response.raise_for_status()
    assert sha256(response.content).hexdigest() == digest, (
        f"checksum mismatch: {path.name}"
    )
    path.write_bytes(response.content)


def run_item(client, unique, scenario, entry, directory):
    case_id = scenario["id"]
    if case_id == "order":
        project, item, binding = _order(client, unique)
    else:
        project = _project(client, unique)
        selected = (1,) if case_id == "password" else (0,)
        ((item, binding),) = _web_cases(
            client, project, fault=case_id == "cart_failure", selected=selected
        )

    body = {
        "project_id": project,
        "source_kind": "SINGLE",
        "item": item,
        "bindings": [binding],
    }
    rejected = _submit(
        client, {**body, "bindings": [{**binding, "digest": "0" * 64}]}, code=409
    )
    entry["unapproved_submission"] = rejected["error"]["code"]
    assert entry["unapproved_submission"] == "APPROVAL_REQUIRED"

    started = monotonic()
    accepted = _submit(client, body)
    entry.update(
        project_id=project,
        plan_run_id=accepted["task_id"],
        version_id=item["version_id"],
    )
    report = _done(client, project, accepted["task_id"], scenario["status"])
    entry["elapsed_seconds"] = round(monotonic() - started, 3)
    write_json(directory / "plan.json", report)
    (attempt,) = report["items"][0]["attempts"]
    assert attempt["cleanup_status"] == "CLEANED"
    assert attempt["evidence_status"] == "COMPLETE"
    entry.update(run_id=attempt["run_id"], run_status=attempt["status"])
    result_url = f"{V1}/test-runs/{attempt['run_id']}"
    result = _expect(client.get(result_url, params={"project_id": project}), 200)
    write_json(directory / "run.json", result)
    steps = result["steps"]
    terminal = steps[-1]
    assert terminal["key"] == scenario["step"]
    assert terminal["assertions_total"] == scenario["assertions"]
    assert all(step["status"] == "PASSED" for step in steps[:-1])
    failure = case_id == "cart_failure"
    assert terminal["assertions_passed"] == (0 if failure else scenario["assertions"])
    assert result["reason_code"] == scenario.get("reason")

    if case_id == "order":
        assert [step["http_status"] for step in steps] == scenario["http_statuses"]
        assert [(step["key"], step["assertions_passed"]) for step in steps[-2:]] == [
            ("final_order", 1),
            ("payments", 1),
        ]
    else:
        case = _expect(
            client.get(
                f"{V1}/test-case-versions/{item['version_id']}",
                params={"project_id": project},
            ),
            200,
        )
        write_json(directory / "case.json", case)
        if case_id == "cart":
            assert case["data"]["product"] == scenario["product"]
            assert case["data"]["quantity"] == scenario["quantity"]
        elif failure:
            assert case["data"]["quantity"] == scenario["expected_quantity"]
        elif case_id == "password":
            assert case["data"]["error"] == scenario["message"]

    if case_id == "cart":
        snapshot = _expect(
            client.get(
                f"{V1}/page-snapshots/{result['page_snapshot_id']}",
                params={"project_id": project},
            ),
            200,
        )
        candidates = snapshot["detail"]["candidates"]
        write_json(directory / "locator.json", candidates)
        assert all(
            candidates[name]["verified"] and candidates[name]["count"] == 1
            for name in scenario["locator_targets"]
        )

    evidence = result["evidence"]
    summary = _expect(
        client.get(
            f"{result_url}/evidence/{evidence['id']}", params={"project_id": project}
        ),
        200,
    )
    assert (
        sha256(canonical(summary["content"]).encode()).hexdigest() == evidence["sha256"]
    )
    write_json(directory / "steps.json", summary)
    if failure:
        attachments = {
            attachment["kind"]: attachment for attachment in result["attachments"]
        }
        for kind, name in {
            "SCREENSHOT": "failure.png",
            "PLAYWRIGHT_TRACE": "trace.zip",
        }.items():
            attachment = attachments[kind]
            download(
                client,
                f"{result_url}/attachments/{attachment['id']}",
                project,
                attachment["sha256"],
                directory / name,
            )
    entry.update(evidence_sha256=evidence["sha256"], evidence_verified=True)


def main():
    fixture = Path(__file__).with_name("phase2_scenarios.json")
    manifest = json.loads(fixture.read_text(encoding="utf-8"))
    output = Path(os.environ["JTP_BENCHMARK_OUTPUT"])
    session = uuid4().hex[:8]
    report = {
        "manifest": manifest,
        "manifest_sha256": sha256(fixture.read_bytes()).hexdigest(),
        "session": session,
        "runs": [],
    }
    with httpx.Client(
        base_url="http://api:8000", trust_env=False, timeout=15
    ) as client:
        for repetition in range(1, manifest["repetitions"] + 1):
            for scenario in manifest["scenarios"]:
                directory = output / f"{repetition:02d}-{scenario['id']}"
                directory.mkdir(exist_ok=False)
                entry = {
                    "scenario": scenario["id"],
                    "repetition": repetition,
                    "evidence_dir": directory.name,
                }
                report["runs"].append(entry)

                def unique(name):
                    return f"p2-{session}-{name}-{uuid4().hex[:10]}"

                try:
                    run_item(client, unique, scenario, entry, directory)
                    entry["passed"] = True
                except (AssertionError, KeyError, ValueError, httpx.HTTPError) as error:
                    entry.update(passed=False, error=f"{type(error).__name__}: {error}")
                write_json(output / "runs.json", report)
                print(
                    directory.name,
                    "PASS" if entry["passed"] else entry["error"],
                    flush=True,
                )
    return 0 if all(entry["passed"] for entry in report["runs"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
