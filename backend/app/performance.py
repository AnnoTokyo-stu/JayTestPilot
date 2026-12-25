"""Approval-bound configuration for the synthetic HTTP performance preview."""

import hashlib
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app import services
from app.core.config import get_settings
from app.core.errors import Conflict, NotFound, ProjectScopeMismatch
from app.db import utcnow
from app.models import Environment, EnvironmentSnapshot, PerformanceRun
from app.security import targets

TEMPLATE_VERSION = "synthetic-http-v1"


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    engine: Literal["k6", "generic", "locust", "jmeter"] = "k6"
    p99_ms: int = Field(default=5000, ge=1, le=30000)
    min_rps: float = Field(default=0, ge=0, le=10)
    script: list[Literal["/openapi.json", "/items/alpha", "/items/beta"]] = Field(
        default=["/openapi.json"], min_length=1, max_length=10
    )
    vus: int = Field(default=2, ge=1, le=5)
    seconds: int = Field(default=10, ge=2, le=60)
    rate: int = Field(default=3, ge=1, le=10)
    expected_status: Literal[200, 404] = 200
    p95_ms: int = Field(default=500, ge=1, le=5000)
    max_error_rate: float = Field(default=0.05, ge=0, le=1)


def fingerprint(snapshot: EnvironmentSnapshot, data: dict, node_count: int | None = None) -> str:
    if data.get("script", ["/openapi.json"]) != ["/openapi.json"] and (
        data.get("engine") != "generic" or snapshot.base_url.rstrip("/") not in targets.HTTP
    ):
        raise Conflict("Custom steps require the generic engine on a synthetic target")
    values = [snapshot.id, snapshot.environment_version, snapshot.base_url, data]
    grant = targets.binding(snapshot.base_url.rstrip("/"))
    if grant:
        targets.authorize(snapshot, "performance", units=data["seconds"] * data["rate"])
        values.append(grant)
    if node_count is not None:
        values.extend((TEMPLATE_VERSION, node_count))
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()


def check_target(env: Environment, engine="performance") -> None:
    if not get_settings().perf_enabled:
        raise Conflict("Performance preview is disabled on this deployment")
    targets.authorize(env, engine)


def snapshot_for(session: Session, row: PerformanceRun) -> EnvironmentSnapshot:
    snapshot = session.get(EnvironmentSnapshot, row.snapshot_id)
    if not snapshot or snapshot.project_id != row.project_id:
        raise ProjectScopeMismatch("Performance environment snapshot is unavailable")
    env = services.get_environment(session, snapshot.environment_id, project_id=row.project_id)
    check_target(env)
    if env.version != snapshot.environment_version:
        raise Conflict("Environment changed; create and approve a new scenario")
    return snapshot


def scoped(session: Session, project_id: str, run_id: str, *, lock=False) -> PerformanceRun:
    row = session.get(PerformanceRun, run_id, with_for_update=lock)
    if not row:
        raise NotFound("Performance run not found")
    if row.project_id != project_id:
        raise ProjectScopeMismatch("Performance run belongs to another project")
    return row


def output(row: PerformanceRun) -> dict:
    return {
        "id": row.id, "state": row.state, "scenario": row.scenario, "digest": row.digest,
        "approved_digest": row.approved_digest, "snapshot_id": row.snapshot_id,
        "node_count": row.node_count, "template_version": TEMPLATE_VERSION,
        "created_at": row.created_at, "result": row.result, "cleanup": row.cleanup,
        "cancel_requested": row.cancel_requested,
    }


def finish(row: PerformanceRun, state: str, result: dict, cleanup: str) -> None:
    row.state, row.result, row.cleanup = state, result, cleanup
    row.updated_at = utcnow()
