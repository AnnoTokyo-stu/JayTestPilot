"""Bounded, engine-independent samples, service telemetry and threshold evaluation."""

import csv
import hashlib
import io
import json
import math
import time

from sqlalchemy import func, select, text

from app.models import AgentTask, PerformanceRun

LOCUST_IMAGE = "locustio/locust@sha256:878af5232072a7379157ddfbb87a63a4be54c854f7bee4626aab4831fcadb88c"


def observe(session, row, runner, elapsed):
    started = time.monotonic()
    session.execute(text("SELECT 1"))
    ping = (time.monotonic() - started) * 1000
    queued = session.scalar(select(func.count()).select_from(PerformanceRun).where(
        PerformanceRun.project_id == row.project_id, PerformanceRun.state == "QUEUED",
    ))
    active = session.scalar(select(func.count()).select_from(AgentTask).where(
        AgentTask.project_id == row.project_id, AgentTask.status == "RUNNING",
    ))
    stats = runner.stats(stream=False, one_shot=True)
    return {
        "elapsed_ms": round(elapsed * 1000), "at_ms": int(time.time() * 1000),
        "db_ping_ms": round(ping, 3), "queued_runs": queued, "active_tasks": active,
        "runner_memory_bytes": stats.get("memory_stats", {}).get("usage"),
        "runner_cpu_ns": stats.get("cpu_stats", {}).get("cpu_usage", {}).get("total_usage"),
    }


def samples(runner, engine):
    output = runner.logs(stdout=True, stderr=True)
    if engine == "jmeter":
        line = next((x for x in output.splitlines() if x.startswith(b"JTP_RESULT ")), None)
        if not line:
            raise ValueError("No JMeter result")
        rows = csv.DictReader(io.StringIO(json.loads(line[11:])["jtl"]))
        return [[int(r["timeStamp"]) + int(r["elapsed"]), int(r["elapsed"]),
                 int(r["responseCode"])] for r in rows]
    return [json.loads(line[11:]) for line in output.splitlines() if line.startswith(b"JTP_SAMPLE ")]


def evaluate(config, points, code):
    budget = config["seconds"] * config["rate"]
    if not points or len(points) > budget or code not in ({0, 99} if config["engine"] == "k6" else {0}):
        return "FAILED", {"reason": "RUNNER_FAILED", "exit_code": code}
    if any(not math.isfinite(ms) or ms < 0 for _, ms, _ in points):
        raise ValueError("Invalid response duration")
    durations = sorted(ms for _, ms, _ in points)
    end = max(ts for ts, _, _ in points)
    start = min(ts - ms for ts, ms, _ in points)
    window = max(config["seconds"], (end - start) / 1000)
    count = len(points)
    failures = sum(status != config["expected_status"] for _, _, status in points)
    metrics = {
        "requests": count, "failed_requests": failures, "error_rate": failures / count,
        "checks": {"passes": count - failures, "fails": failures},
        "window_seconds": window, "requests_per_second": count / window,
        "dropped_iterations": budget - count,
        **{f"p{p}_ms": durations[math.ceil(count * p / 100) - 1] for p in (95, 99)},
    }
    checks = {
        "p95_ms": metrics["p95_ms"] <= config["p95_ms"],
        "p99_ms": metrics["p99_ms"] <= config["p99_ms"],
        "error_rate": metrics["error_rate"] <= config["max_error_rate"],
        "min_rps": metrics["requests_per_second"] >= config["min_rps"],
        "status": failures == 0,
        "engine": code == 0,
    }
    alerts = [key for key, passed in checks.items() if not passed]
    metrics["thresholds"] = {k: {"limit": {"ok": v}} for k, v in checks.items()}
    summary = json.dumps(metrics, sort_keys=True).encode()
    return ("FAILED" if alerts else "SUCCEEDED"), {
        "reason": "THRESHOLD_FAILED" if alerts else "PASSED", "metrics": metrics,
        "engine": config["engine"], "alerts": alerts, "samples": points,
        "summary_sha256": hashlib.sha256(summary).hexdigest(), "exit_code": code,
    }
