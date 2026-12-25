"""Exercise configurable input and link repairs on the isolated browser fixture."""

import argparse
import json
from pathlib import Path
from uuid import uuid4

import httpx
from locator_maintenance import Acceptance, seed, write


def check_target(client, output, mode_file, target, changed, *, scope=None):
    output.mkdir(exist_ok=True)
    mode_file.write_text("original\n", encoding="utf-8")
    config = seed(client)
    bench = Acceptance(client, config, output, mode_file)
    source = bench.get(f"web-scripts/{config['login']}")
    script = source["id"]
    baseline = bench.check("baseline", script, target, "HEALTHY")
    if target == "email":
        for mode, count in (("input-missing", 0), ("input-ambiguous", 2)):
            bench.mode(mode)
            blocked = bench.check(mode, script, target, "BLOCKED", baseline["id"])
            assert blocked["locator_result"]["control_count"] == count
            bench.repair("blocked", script, blocked["id"], code=409)
        bench.post(
            f"web-scripts/{script}/locator-checks",
            {"target": target, "baseline_id": baseline["id"], "anchor": "#other-input"},
            400,
        )
    bench.mode(changed)
    if target == "email":
        no_baseline = bench.check("unknown-identity", script, target, "BLOCKED", scope=scope)
        bench.repair("blocked", script, no_baseline["id"], code=409)
    observed = bench.check("changed", script, target, "REPAIRABLE", baseline["id"], scope=scope)
    draft = bench.repair(
        "repair-draft", script, observed["id"], candidate="role" if target == "login_link" else "id"
    )
    prior = source["ir"]["locators"]
    updated = draft["ir"]["locators"]
    assert all(updated[key] == value for key, value in prior.items() if key != target)
    bench.post(f"web-scripts/{draft['id']}/runs", {"digest": draft["digest"]}, 409, key=uuid4().hex)
    bench.approve(draft)
    passed = bench.run("approved-run", draft, "SUCCEEDED")
    if target == "login_link":
        bench.mode("link-drift")
        recheck = bench.check("second-change", draft["id"], target, "REPAIRABLE")
        newer = bench.repair("second-draft", draft["id"], recheck["id"], candidate="role")
        bench.approve(newer)
        bench.mode(changed)
        stale = bench.run("drift-blocked", newer, "FAILED", reason="LOCATOR_STALE")
        assert [step["key"] for step in stale["steps"]] == ["locator_guard"]
    assert (
        passed["steps"][-1]["key"] == "rejected" and passed["steps"][-1]["assertions_passed"] == 1
    )
    assert passed["case_version_id"] == source["case_version_id"]
    assert bench.get(f"web-scripts/{script}")["digest"] == source["digest"]
    return {
        "project": config["project"],
        "script": script,
        "snapshot": observed["id"],
        "run": passed["run_id"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--mode-file", required=True, type=Path)
    parser.add_argument("--target", choices=("email", "password", "login_link"))
    args = parser.parse_args()
    with httpx.Client(base_url=args.api, trust_env=False, timeout=20) as client:
        try:
            evidence = args.output / "verified.json"
            result = json.loads(evidence.read_text(encoding="utf-8")) if args.target and evidence.exists() else {}
            for name, mode, scope in (
                ("email", "input-moved", "#relocated-login-input"),
                ("password", "password-renamed", None),
                ("login_link", "link-renamed", None),
            ):
                if args.target and name != args.target:
                    continue
                result[name] = check_target(
                    client, args.output / name, args.mode_file, name, mode, scope=scope
                )
                write(evidence, result)
        finally:
            args.mode_file.write_text("original\n", encoding="utf-8")


if __name__ == "__main__":
    main()
