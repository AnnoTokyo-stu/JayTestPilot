"""Create, approve and monitor project performance runs."""

from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app import performance, services
from app.api.v1 import Db
from app.core.config import get_settings
from app.core.errors import ApprovalRequired, Conflict, NotFound
from app.core.logging import request_id_var
from app.models import CompatibilityRun, EnvironmentSnapshot, PerformanceRun
from app.security.access import actor
from app.workers import perf_cluster, perf_jobs

router = APIRouter(prefix="/performance-runs")


class Context(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=32)


class RequestRun(Context):
    environment_id: str = Field(min_length=1, max_length=32)
    scenario: performance.Scenario
    node_count: Annotated[int, Field(strict=True, ge=1, le=2)] | None = None


class Approval(Context):
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")


def audit(session: Db, row: PerformanceRun, action: str):
    services.audit(
        session, actor=actor(), action=action, resource_type="performance_run",
        resource_ref=row.id, project_id=row.project_id, request_id=request_id_var.get(),
        digest=row.digest, state=row.state,
    )


@router.post("", status_code=201)
def create(session: Db, data: RequestRun):
    services.lock_project(session, data.project_id)
    env = services.get_environment(session, data.environment_id, project_id=data.project_id)
    performance.check_target(env)
    if data.node_count is not None and get_settings().access_mode != "enterprise":
        raise Conflict("Named performance Workers require enterprise access mode")
    if data.node_count and min(data.scenario.rate, data.scenario.vus) < data.node_count:
        raise Conflict("The total request rate and virtual users must each cover every Worker")
    snapshot = services.snapshot_environment(session, env)
    scenario = data.scenario.model_dump()
    row = PerformanceRun(
        id=services.new_id("perf"), project_id=data.project_id, snapshot_id=snapshot.id,
        state="PENDING_REVIEW", scenario=scenario, node_count=data.node_count,
        digest=performance.fingerprint(snapshot, scenario, data.node_count),
    )
    session.add(row)
    audit(session, row, "performance.create")
    session.commit()
    return performance.output(row)


@router.post("/{run_id}/approve")
def approve(session: Db, run_id: str, data: Approval):
    row = performance.scoped(session, data.project_id, run_id, lock=True)
    snapshot = performance.snapshot_for(session, row)
    if row.digest != performance.fingerprint(snapshot, row.scenario, row.node_count):
        raise ApprovalRequired("Target changed; submit a new scenario")
    if row.state == "APPROVED" and row.approved_digest == data.digest:
        return performance.output(row)
    if row.state != "PENDING_REVIEW" or row.digest != data.digest:
        raise ApprovalRequired("Approve the current scenario digest first")
    row.state, row.approved_digest = "APPROVED", row.digest
    audit(session, row, "performance.approve")
    session.commit()
    return performance.output(row)


@router.post("/{run_id}/start", status_code=202)
def start(session: Db, run_id: str, data: Context):
    services.lock_project(session, data.project_id)
    row = performance.scoped(session, data.project_id, run_id, lock=True)
    if row.state in {"QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED", "TIMEOUT"}:
        return performance.output(row)
    snapshot = performance.snapshot_for(session, row)
    if row.state != "APPROVED" or row.approved_digest != performance.fingerprint(
        snapshot, row.scenario, row.node_count,
    ):
        raise ApprovalRequired("Approve the current scenario digest first")
    active = session.scalar(select(PerformanceRun.id).where(
        PerformanceRun.project_id == data.project_id, PerformanceRun.state.in_(("QUEUED", "RUNNING")),
    ).limit(1))
    if active or session.scalar(select(CompatibilityRun.id).where(
        CompatibilityRun.project_id == data.project_id,
        CompatibilityRun.parameters["kind"].as_string() == "jmeter",
        CompatibilityRun.state.in_(("QUEUED", "RUNNING")),
    ).limit(1)):
        raise Conflict("Another performance run is active in this project")
    shards = perf_cluster.reserve(session, row) if row.node_count else []
    row.state = "QUEUED"
    audit(session, row, "performance.start")
    session.commit()
    if row.node_count:
        for shard in shards:
            perf_cluster.dispatch(shard)
    else:
        perf_jobs.dispatch(row.id)
    return performance.output(row)


@router.post("/{run_id}/cancel")
def cancel(session: Db, run_id: str, data: Context):
    row = performance.scoped(session, data.project_id, run_id, lock=True)
    if row.node_count and row.state in perf_cluster.ACTIVE and not row.cancel_requested:
        perf_cluster.cancel(session, row)
    elif row.state in {"PENDING_REVIEW", "APPROVED", "QUEUED"}:
        performance.finish(row, "CANCELLED", {"reason": "CANCELLED"}, "NOT_STARTED")
    elif row.state == "RUNNING" and not row.cancel_requested:
        row.cancel_requested = True
    else:
        return performance.output(row)
    audit(session, row, "performance.cancel")
    session.commit()
    return performance.output(row)


@router.get("")
def runs(session: Db, project_id: str, page: Annotated[int, Query(ge=1, le=10_000)] = 1):
    services.get_project(session, project_id)
    rows = list(session.scalars(select(PerformanceRun).where(PerformanceRun.project_id == project_id)
        .order_by(PerformanceRun.created_at.desc(), PerformanceRun.id).offset((page - 1) * 25).limit(26)))
    return {"enabled": get_settings().perf_enabled,
            "cluster_enabled": get_settings().perf_enabled and get_settings().access_mode == "enterprise",
            "items": [performance.output(row) for row in rows[:25]],
            "has_more": len(rows) > 25}


@router.get("/{run_id}/comparison")
def comparison(session: Db, project_id: str, run_id: str, baseline_id: str):
    row = performance.scoped(session, project_id, run_id)
    baseline = performance.scoped(session, project_id, baseline_id)
    target, reference = (session.get(EnvironmentSnapshot, item.snapshot_id) for item in (row, baseline))
    if (row.id == baseline.id or row.state != "SUCCEEDED" or baseline.state != "SUCCEEDED"
            or row.scenario != baseline.scenario or row.node_count != baseline.node_count
            or (target.environment_id, target.environment_version) !=
            (reference.environment_id, reference.environment_version)):
        raise Conflict("Compare successful runs of the same scenario, environment revision and Worker count")
    metric_group = "aggregate" if row.node_count else "metrics"
    p95 = "max_node_p95_ms" if row.node_count else "p95_ms"
    actual, initial = row.result[metric_group], baseline.result[metric_group]
    metrics = ("requests", "requests_per_second", "error_rate", "dropped_iterations", p95)
    p99 = "max_node_p99_ms" if row.node_count else "p99_ms"
    if actual.get(p99) is not None and initial.get(p99) is not None:
        metrics += (p99,)
    return {
        "run_id": row.id, "baseline_id": baseline.id, "template_version": performance.TEMPLATE_VERSION,
        "metrics": {
            key: {"baseline": initial[key], "current": actual[key], "delta": actual[key] - initial[key]}
            for key in metrics
        },
    }


@router.get("/{run_id}/summary")
def summary(session: Db, project_id: str, run_id: str):
    row = performance.scoped(session, project_id, run_id)
    if row.result is None:
        raise NotFound("Performance summary is not available")
    return JSONResponse(row.result, headers={"Content-Disposition": f'attachment; filename="{row.id}.json"'})
