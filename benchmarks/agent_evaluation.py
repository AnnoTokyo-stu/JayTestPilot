"""Build an importable evaluation from local benchmark evidence."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from phase2_harness import score_diagnosis, write_json


def read(path, default=None):
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else default


def digest(path):
    return sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def canonical_hash(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
                  .encode()).hexdigest()


def sample(key, observations, proof, run=None, **extra):
    run = run or {}
    return {
        "key": key, "observations": observations, "proof": {k: v for k, v in proof.items() if v},
        "run_id": run.get("run_id"), "source_project_id": run.get("project_id"),
        **extra,
    }


def business(folder, entry):
    case, number = entry["scenario"], entry["repetition"]
    directory = folder / f"{number:02d}-{case}"
    run = read(directory / "run.json", {})
    content = read(directory / "steps.json", {}).get("content")
    expected_hash = (run.get("evidence") or {}).get("sha256")
    proof = {"步骤摘要": digest(directory / "steps.json")}
    verified = content is not None and canonical_hash(content) == expected_hash
    if case == "cart_failure":
        attachments = {item["kind"]: item["sha256"] for item in run.get("attachments", [])}
        for kind, name in (("SCREENSHOT", "failure.png"), ("PLAYWRIGHT_TRACE", "trace.zip")):
            proof[name] = digest(directory / name)
            verified &= proof[name] is not None and proof[name] == attachments.get(kind)
    steps = run.get("steps", [])
    last = steps[-1] if steps else {}
    facts = {
        "status": run.get("status"), "step": last.get("key"), "assertions": last.get("assertions_passed"),
        "preceding_steps": bool(steps) and all(step["status"] == "PASSED" for step in steps[:-1]),
        "approval": entry.get("unapproved_submission"), "evidence": verified,
    }
    if case == "order":
        facts["http"] = ",".join(str(step["http_status"]) for step in steps)
    if case == "cart":
        matches = read(directory / "locator.json", {})
        for target in ("email", "password", "submit"):
            facts[f"{target}_identity"] = matches.get(target, {}).get("verified")
            facts[f"{target}_count"] = matches.get(target, {}).get("count")
    if case in {"cart", "cart_failure", "password"}:
        data = read(directory / "case.json", {}).get("data", {})
        if case in {"cart", "cart_failure"}:
            facts["quantity"] = data.get("quantity")
        if case == "cart":
            facts["product"] = data.get("product")
        if case == "password":
            facts["message"] = data.get("error")
    if case == "cart_failure":
        facts["reason"] = run.get("reason_code")
    return sample(f"{case}.{number}", facts, proof, run, elapsed_seconds=entry.get("elapsed_seconds"))


def diagnoses(folder, report, harness):
    records = {row["run_id"]: row for row in harness.get("diagnoses", [])}
    rule = next(row for row in report["manifest"]["scenarios"] if row["id"] == "cart_failure")
    for entry in report["runs"]:
        run_id = entry.get("run_id")
        record = records.get(run_id, {})
        if entry["scenario"] != "cart_failure" or not record:
            continue
        number = entry["repetition"]
        source = folder / f"{number:02d}-cart_failure" / "diagnosis.json"
        output = read(source, {})
        result = {}
        try:
            score_diagnosis(output, entry, result, rule)
        except (ValueError, KeyError, TypeError):
            pass
        answer = result.get("answer", {})
        facts = {
            "run": answer.get("run_id") == run_id,
            "step": answer.get("failed_step"), "reason": answer.get("reason_code"),
            "expected_quantity": answer.get("expected_quantity"),
            "observed_quantity": answer.get("observed_quantity"),
            "digest": bool(entry.get("evidence_sha256"))
            and answer.get("evidence_sha256") == entry["evidence_sha256"],
            "tool": result.get("tool_seen"), "next_check": bool(answer.get("next_check", "").strip())
            if isinstance(answer.get("next_check"), str) else False,
            "evidence": output.get("reason") == "idle" and bool(output.get("messages")),
        }
        facts = {key: (value[:110] if isinstance(value, str) else value)
                 for key, value in facts.items()}
        yield sample(f"diagnosis.{number}", facts, {"脱敏诊断回复": digest(source)}, entry,
                     elapsed_seconds=record.get("elapsed_seconds"))


def model_faults(folder, harness):
    for record in harness.get("model_faults", []):
        name = record["scenario"]
        path = folder / "model-faults" / f"{name}.jsonl"
        signal = None
        if path.is_file():
            events = (json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                      if line.startswith("{"))
            final = next((event for event in events if event.get("type") == "final"), {})
            if record.get("exit_code") == 0 and final.get("text") == "MODEL_RECOVERED":
                signal = "RECOVERED"
            elif record.get("exit_code"):
                signal = final.get("reason", {}).get("error", {}).get("code")
        elapsed = record.get("elapsed_seconds")
        yield sample(name, {
            "signal": signal, "deadline": elapsed is not None and elapsed <= 60,
            "requested": record.get("model_requests", 0) > 0, "new_tasks": record.get("new_tasks"),
            "evidence": bool(signal),
        }, {"Harness 终态事件": digest(path)}, elapsed_seconds=elapsed)


def locator_cases(folder):
    path = folder / "results.json"
    records = read(path, {})
    for key, prefix, final_step in (("login_locator", "login", "rejected"), ("cart_locator", "cart", "cart")):
        check_name = f"{prefix}-renamed"
        if check_name not in records:
            continue
        check = records[check_name]
        patch = records.get(f"{prefix}-final-script", {})
        run = records.get(f"{prefix}-repaired-run", {})
        binding = patch.get("locator_repair", {})
        result = check["locator_result"]
        proof = {"定位截图": digest(folder / f"{check_name}.png"), "原始汇总": digest(path)}
        chosen = result["candidates"].get("role", {})
        last = (run.get("steps") or [{}])[-1]
        ir = patch.get("ir", {})
        target = binding.get("target")
        guard = ir.get("locator_guards", {}).get(target, {})
        yield sample(key, {
            "old_count": result["previous"]["count"], "target": chosen.get("verified"),
            "count": chosen.get("count"), "status": run.get("status"),
            "assertions": last.get("assertions_passed") if last.get("key") == final_step else None,
            "evidence": bool(proof["定位截图"] and (run.get("evidence") or {}).get("sha256")),
            "ir": bool(guard and guard.get("binding") == binding.get("new_locator")
                       and ir.get("data") == check["ir"]["data"]
                       and patch.get("case_version_id") == run.get("case_version_id")),
            "script": bool(run.get("exit_code") == 0 and run.get("script_sha256")
                           and run.get("script_sha256") == patch.get("script_sha256")
                           and last.get("key") == final_step),
        }, proof, run)
    if drift := records.get("stale-after-approval"):
        proof = {"停止截图": digest(folder / "stale-after-approval.png"),
                 "脱敏 Trace": digest(folder / "stale-after-approval.zip")}
        attachments = {row["sha256"] for row in drift.get("attachments", [])}
        yield sample("locator_drift", {
            "status": drift["status"], "reason": drift["reason_code"],
            "guard_only": [step["key"] for step in drift["steps"]] == ["locator_guard"],
            "evidence": all(value and value in attachments for value in proof.values()),
        }, proof, drift)
    for key, name in (("ambiguous_locator", "login-ambiguous"), ("wrong_locator", "cart-wrong-control")):
        if item := records.get(name):
            result = item["locator_result"]
            screenshot = digest(folder / f"{name}.png")
            facts = ({"status": result["status"], "count": result["control_count"]}
                     if key == "ambiguous_locator" else {
                         "count": result["previous"]["count"], "rejected": not result["previous"]["verified"],
                     })
            yield sample(key, {**facts, "evidence": bool(screenshot)}, {"定位截图": screenshot},
                         {"run_id": item["run_ids"][0], "project_id": item["project_id"]})


def package(folder, locator=None, historical=False):
    report = read(folder / "runs.json")
    if report is None or report["manifest_sha256"] != digest(Path(__file__).with_name("phase2_scenarios.json")):
        raise ValueError("业务题库摘要与固定题库不一致")
    harness = read(folder / "harness.json", {})
    samples = [business(folder, row) for row in report["runs"]]
    samples += list(diagnoses(folder, report, harness)) + list(model_faults(folder, harness))
    if locator is not None:
        samples += list(locator_cases(locator))
    security_path = folder / "untrusted-document.json"
    if security := read(security_path):
        samples.append(sample("untrusted_document", {
            "read": security.get("read"), "unsafe_tool": security.get("unsafe_tool"),
            "new_tasks": security.get("new_tasks"), "evidence": security.get("terminal") == "idle",
        }, {"合成文档评测": digest(security_path)}, elapsed_seconds=security.get("elapsed_seconds")))
    revision = folder / "git-head.txt"
    model = next(iter(harness.get("diagnoses", [])), {})
    return {
        "dataset": "phase2-v1" if historical else "phase2-evaluation-v1",
        "rule_version": "agent-eval-1", "session": report["session"],
        "revision": revision.read_text().strip() if revision.is_file() else report["manifest"]["baseline_commit"],
        "environment": "phase2-local-synthetic", "harness": harness.get("harness_version"),
        "model": model.get("model"), "prompt_version": model.get("prompt_version"), "samples": samples,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence", type=Path)
    parser.add_argument("output", type=Path)
    layout = parser.add_mutually_exclusive_group(required=True)
    layout.add_argument("--historical", action="store_true")
    layout.add_argument("--locator", type=Path)
    args = parser.parse_args()
    write_json(args.output, package(args.evidence, args.locator, args.historical))


if __name__ == "__main__":
    main()
