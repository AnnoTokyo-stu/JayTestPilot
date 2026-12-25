"""Project quality reports from terminal executions, actual coverage and scored evaluations."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from sqlalchemy import func, select

from app import evaluation, services, traceability
from app.core.errors import NotFound, ValidationFailed
from app.core.ids import new_id
from app.flow_compile import canonical, sha256
from app.models import (
    AgentEvaluation,
    AgentTask,
    EnvironmentSnapshot,
    ExecutionRun,
    ExecutionStep,
    PreflightRun,
    QualityCoverageSnapshot,
    WebArtifact,
)
from app.task_types import CANCELLED, FAILED, SUCCEEDED, TIMEOUT

Grain = Literal["day", "week"]
Channel = Literal["all", "api", "web"]
REPORT_ZONE = timezone(timedelta(hours=8))
DAY = timedelta(days=1)
OUTCOMES = (SUCCEEDED, FAILED, TIMEOUT, CANCELLED)
TASK_TYPES = {"api": "api_business_flow_run", "web": "web_case_run"}


@dataclass(frozen=True)
class Window:
    start: date
    end: date
    grain: Grain = "day"

    def __post_init__(self):
        if not 0 <= (self.end - self.start).days < 366 or self.end == date.max:
            raise ValidationFailed("请选择不超过 366 天的有效日期范围")

    @property
    def bounds(self):
        return (
            datetime.combine(self.start, time.min, REPORT_ZONE),
            datetime.combine(self.end + DAY, time.min, REPORT_ZONE),
        )

    def bucket(self, when):
        day = when.astimezone(REPORT_ZONE).date()
        return day if self.grain == "day" else max(self.start, day - day.weekday() * DAY)

    def periods(self):
        start = self.start
        while start <= self.end:
            span = 0 if self.grain == "day" else min((self.end - start).days, 6 - start.weekday())
            end = start + span * DAY
            yield start, end
            if end == self.end:
                break
            start = end + DAY


def _final_runs(project_id, window, channel):
    task, run = AgentTask, ExecutionRun
    finished = func.coalesce(run.finished_at, task.updated_at)
    reason = func.coalesce(run.reason_code, task.reason_code, "UNSPECIFIED")
    lower, upper = window.bounds
    types = tuple(TASK_TYPES.values()) if channel == "all" else (TASK_TYPES[channel],)
    return (
        select(task.id.label("task_id"), run.id.label("run_id"), task.status, reason.label("reason"),
               finished.label("finished_at"), task.attempt_count, task.task_type,
               EnvironmentSnapshot.environment_id, EnvironmentSnapshot.environment_version,
               WebArtifact.case_version_id, WebArtifact.script_sha256.label("web_script"),
               PreflightRun.flow_id, PreflightRun.script_sha256.label("api_script"))
        .select_from(task)
        .outerjoin(run, (run.task_id == task.id) & (run.attempt == task.attempt_count)
                   & (run.project_id == task.project_id))
        .join(EnvironmentSnapshot, (EnvironmentSnapshot.id == task.environment_snapshot_id)
              & (EnvironmentSnapshot.project_id == task.project_id))
        .outerjoin(WebArtifact, (WebArtifact.id == task.web_artifact_id)
                   & (WebArtifact.project_id == task.project_id))
        .outerjoin(PreflightRun, (PreflightRun.id == task.preflight_id)
                   & (PreflightRun.project_id == task.project_id))
        .where(task.project_id == project_id, task.task_type.in_(types), task.status.in_(OUTCOMES),
               finished >= lower, finished < upper)
    )


def _counts(statuses, retries):
    denominator = statuses[SUCCEEDED] + statuses[FAILED] + statuses[TIMEOUT]
    return {
        "total": sum(statuses.values()), "passed": statuses[SUCCEEDED],
        "failed": statuses[FAILED], "timeout": statuses[TIMEOUT], "cancelled": statuses[CANCELLED],
        "retries": retries, "eligible": denominator,
        "pass_rate": statuses[SUCCEEDED] / denominator if denominator else None,
    }


def _stability(rows):
    groups = defaultdict(list)
    for row in rows:
        version = row.case_version_id or row.flow_id
        script = row.web_script or row.api_script
        if (version and script and row.run_id and row.status != CANCELLED):
            key = (row.task_type, version, script, row.environment_id, row.environment_version)
            groups[key].append(row)
    repeated = [results for results in groups.values() if len(results) > 1]
    different = []
    for results in repeated:
        outcomes = {row.status: row.run_id for row in results}
        if len(outcomes) > 1:
            latest = results[0]
            different.append({
                "kind": "web" if latest.task_type == TASK_TYPES["web"] else "api",
                "version_id": latest.case_version_id or latest.flow_id,
                "environment_id": latest.environment_id, "environment_version": latest.environment_version,
                "observations": len(results), "examples": outcomes,
            })
    return {"comparable": len(repeated), "inconsistent": len(different), "examples": different[:20]}


def _snapshot(record):
    return {"id": record.id, "created_at": record.created_at, "summary": record.summary}


def capture(session, project_id, *, actor, request_id):
    services.lock_project(session, project_id)
    current = traceability.coverage(session, project_id)
    now = datetime.fromisoformat(current["as_of"])
    keys = ("requirement_id", "document_id", "document_source", "document_revision", "source_location",
            "review_status", "covered", "script_ready", "execution_passed")
    requirements = [{key: row[key] for key in keys} for row in current["requirements"]]
    digest = sha256(canonical([current["summary"], requirements]))
    previous = session.scalar(select(QualityCoverageSnapshot).where(
        QualityCoverageSnapshot.project_id == project_id,
    ).order_by(QualityCoverageSnapshot.created_at.desc(), QualityCoverageSnapshot.id.desc()).limit(1))
    if (previous and previous.digest == digest
        and previous.created_at.astimezone(REPORT_ZONE).date() == now.astimezone(REPORT_ZONE).date()):
        return _snapshot(previous)
    record = QualityCoverageSnapshot(id=new_id("cov"), project_id=project_id, created_at=now,
                                     digest=digest, summary=current["summary"], requirements=requirements)
    session.add(record)
    services.audit(session, actor=actor, action="quality_coverage.capture", resource_type="quality_coverage",
                   resource_ref=record.id, project_id=project_id, request_id=request_id)
    session.commit()
    return _snapshot(record)


def coverage_detail(session, project_id, snapshot_id):
    item = session.scalar(select(QualityCoverageSnapshot).where(
        QualityCoverageSnapshot.project_id == project_id, QualityCoverageSnapshot.id == snapshot_id,
    ))
    if item is None:
        raise NotFound("找不到该项目的覆盖快照")
    return {**_snapshot(item), "requirements": item.requirements}


def _evaluation_trend(session, project_id, lower, upper):
    baselines = {}
    results = []
    records = session.scalars(select(AgentEvaluation).where(
        AgentEvaluation.project_id == project_id, AgentEvaluation.created_at < upper,
    ).order_by(AgentEvaluation.created_at, AgentEvaluation.id))
    for item in records:
        meta = item.metadata_json
        key = (meta["environment"], meta["rule_version"])
        baseline = baselines.setdefault(key, item)
        if item.created_at < lower:
            continue
        changes = evaluation.compare_rows(item.result["rows"], baseline.result["rows"])
        common = {sample for sample, change in changes.items() if change != "NEW"}
        results.append({
            "id": item.id, "created_at": item.created_at, "session": meta["session"],
            "dataset": meta["dataset"], "rule_version": meta["rule_version"],
            "prompt_version": meta.get("prompt_version"), "model": meta.get("model"),
            "baseline_id": baseline.id if baseline.id != item.id else None,
            "comparable": len(common),
            "passed": sum(row["passed"] for row in item.result["rows"] if row["key"] in common),
            "regressed": sum(value == "REGRESSED" for value in changes.values()),
            "improved": sum(value == "IMPROVED" for value in changes.values()),
            "gate_failed": item.result["gate_failed"],
        })
    return results


def report(session, project_id, window, channel):
    from app import model_costs

    services.get_project(session, project_id)
    rows = list(session.execute(_final_runs(project_id, window, channel)))
    statuses, repeats, reasons = defaultdict(Counter), Counter(), Counter()
    observations = defaultdict(list)
    for row in rows:
        bucket = window.bucket(row.finished_at)
        statuses[bucket][row.status] += 1
        repeats[bucket] += max(row.attempt_count - 1, 0)
        observations[bucket].append(row)
        if row.status in (FAILED, TIMEOUT):
            reasons[row.reason] += 1
    lower, upper = window.bounds
    snapshots = list(session.scalars(select(QualityCoverageSnapshot).where(
        QualityCoverageSnapshot.project_id == project_id, QualityCoverageSnapshot.created_at >= lower,
        QualityCoverageSnapshot.created_at < upper,
    ).order_by(QualityCoverageSnapshot.created_at, QualityCoverageSnapshot.id)))
    saved = {window.bucket(snapshot.created_at): _snapshot(snapshot) for snapshot in snapshots}
    report_periods = []
    for start, end in window.periods():
        stability = _stability(observations[start])
        report_periods.append({
            "start": start, "end": end, **_counts(statuses[start], repeats[start]),
            "coverage": saved.get(start), "repeat_groups": stability["comparable"],
            "inconsistent_groups": stability["inconsistent"],
        })
    return {
        "periods": report_periods,
        "total": _counts(Counter(row.status for row in rows), sum(repeats.values())),
        "failure_groups": [{"reason": reason, "total": total}
                           for reason, total in sorted(reasons.items(), key=lambda it: (-it[1], it[0]))],
        "stability": _stability(rows),
        "coverage": {"current": traceability.coverage(session, project_id)["summary"],
                     "snapshots": [_snapshot(snapshot) for snapshot in reversed(snapshots)]},
        "evaluations": _evaluation_trend(session, project_id, lower, upper),
        "model_cost": model_costs.trend(session, project_id, window),
    }


def failure_details(session, project_id, window, channel, reason, page):
    services.get_project(session, project_id)
    final = _final_runs(project_id, window, channel).subquery()
    rows = session.execute(select(final).where(final.c.reason == reason, final.c.status.in_((FAILED, TIMEOUT)))
                           .order_by(final.c.finished_at.desc(), final.c.task_id)
                           .offset((page - 1) * 20).limit(21)).all()
    run_ids = [row.run_id for row in rows[:20] if row.run_id]
    first_failed = {}
    if run_ids:
        steps = session.scalars(select(ExecutionStep).where(ExecutionStep.run_id.in_(run_ids))
                                .order_by(ExecutionStep.ordinal))
        for step in steps:
            if step.summary.get("status") == FAILED:
                first_failed.setdefault(step.run_id, step.summary.get("key"))
    return {"items": [
        {"task_id": row.task_id, "run_id": row.run_id, "status": row.status,
         "finished_at": row.finished_at, "step": first_failed.get(row.run_id)}
        for row in rows[:20]
    ], "has_more": len(rows) > 20}
