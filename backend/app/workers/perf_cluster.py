"""Reserve dedicated performance Workers and aggregate their durable results."""

import logging
from datetime import timedelta

from docker.errors import DockerException
from requests.exceptions import RequestException
from sqlalchemy import select

from app import performance
from app.core.config import get_settings
from app.core.errors import AuthenticationRequired, Conflict, DomainError
from app.db import get_sessionmaker, utcnow
from app.models import PerformanceRun, PerformanceShard, RunnerNode
from app.security.access import enterprise_identity, runner_project_ids, token_digest
from app.workers import nodes, perf_jobs
from app.workers.api_runner import docker_client
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)
ACTIVE = ("QUEUED", "RUNNING")


def is_worker() -> bool:
    return bool(get_settings().runner_performance_only and nodes.node_id())


def parts(session, run_id):
    return list(session.scalars(select(PerformanceShard).where(
        PerformanceShard.run_id == run_id,
    ).order_by(PerformanceShard.position)))


def reserve(session, row):
    ids = [node.id for node in nodes.project_nodes(session, row.project_id)
           if node.resources.get("performance_only")]
    registered = list(session.scalars(select(RunnerNode).where(RunnerNode.id.in_(ids))
        .order_by(RunnerNode.id).with_for_update().execution_options(populate_existing=True)))
    busy = set(session.scalars(select(PerformanceShard.node_id).where(
        PerformanceShard.node_id.in_(ids),
        (PerformanceShard.state.in_(ACTIVE)) | (PerformanceShard.cleanup == "ERROR"),
    )))
    idle = [node for node in registered if node.id not in busy and nodes.live(node)
            and not node.draining and node.resources.get("performance_enabled")
            and row.project_id in node.project_ids]
    if len(idle) < row.node_count:
        raise Conflict("Insufficient authorized performance Workers with a free slot")
    shards = []
    for index, node in enumerate(idle[:row.node_count]):
        rate, remainder = divmod(row.scenario["rate"], row.node_count)
        vus, extra = divmod(row.scenario["vus"], row.node_count)
        shard = PerformanceShard(
            run_id=row.id, position=index, node_id=node.id, state="QUEUED",
            rate=rate + int(index < remainder), vus=vus + int(index < extra),
        )
        session.add(shard)
        shards.append(shard)
    return shards


def settle(shard, state, result, cleanup):
    shard.state, shard.result, shard.cleanup = state, result, cleanup
    shard.finished_at = utcnow()


def aggregate(shards):
    values = [shard.result["metrics"] for shard in shards if "metrics" in shard.result]
    total = sum(item["requests"] for item in values)
    failures = sum(item["failed_requests"] for item in values)
    return {
        "max_node_p99_ms": max((v["p99_ms"] for v in values if v.get("p99_ms") is not None), default=None),
        "requests": total,
        "failed_requests": failures,
        "requests_per_second": sum(item["requests_per_second"] for item in values),
        "max_node_p95_ms": max((item["p95_ms"] for item in values if item["p95_ms"] is not None), default=None),
        "error_rate": failures / total if total else None,
        "dropped_iterations": sum(item["dropped_iterations"] for item in values),
        "complete": len(shards) == len(values),
    }


def finalize(row, shards):
    if any(shard.state in ACTIVE for shard in shards):
        return
    reason = next((failure for failure in (
        "RUNNER_LOST", "APPROVAL_INVALID", "RUNNER_FAILED", "RUNNER_TIMEOUT", "THRESHOLD_FAILED",
    ) if any(shard.result["reason"] == failure for shard in shards)), "PASSED")
    if row.cancel_requested:
        state, reason = "CANCELLED", "CANCELLED"
    else:
        state = {"PASSED": "SUCCEEDED", "RUNNER_TIMEOUT": "TIMEOUT"}.get(reason, "FAILED")
    cleanup = "ERROR" if any(shard.cleanup == "ERROR" for shard in shards) else (
        "NOT_STARTED" if all(shard.cleanup == "NOT_STARTED" for shard in shards) else "CLEAN"
    )
    result = {
        "reason": reason, "template_version": performance.TEMPLATE_VERSION, "approved_digest": row.approved_digest,
        "node_count": row.node_count, "aggregate": aggregate(shards),
        "shards": [{
            "node_id": shard.node_id, "position": shard.position, "state": shard.state, "cleanup": shard.cleanup,
            "rate": shard.rate, "vus": shard.vus, "result": shard.result,
            "started_at": shard.started_at.isoformat() if shard.started_at else None,
            "finished_at": shard.finished_at.isoformat(),
        } for shard in shards],
    }
    performance.finish(row, state, result, cleanup)


def cancel(session, row):
    row.cancel_requested = True
    shards = parts(session, row.id)
    for shard in shards:
        if shard.state == "QUEUED":
            settle(shard, "CANCELLED", {"reason": "CANCELLED"}, "NOT_STARTED")
    finalize(row, shards)


def dispatch(shard):
    try:
        run_partition.apply_async(args=[shard.run_id, shard.position], queue=nodes.queue(shard.node_id), retry=False)
    except Exception:  # noqa: BLE001 - periodic reconciliation retries broker failures
        logger.warning("performance_partition_dispatch_unavailable", extra={"run_id": shard.run_id})


def owner(session):
    if not is_worker():
        return None
    digest = token_digest(get_settings().runner_token.get_secret_value())
    if digest is None:
        return None
    try:
        identity = enterprise_identity(session, digest, "runner")
    except AuthenticationRequired:
        return None
    node = session.get(RunnerNode, nodes.node_id())
    return node.id if node and node.actor_id == identity.account_id else None


def runner_id(run_id, position):
    return f"{run_id}-shard-{position}"


@celery_app.task(name="JayTestPilot.run_performance_partition", time_limit=100)
def run_partition(run_id: str, position: int):
    with get_sessionmaker()() as session:
        row = session.get(PerformanceRun, run_id, with_for_update=True)
        if not row or row.state not in ACTIVE or row.cancel_requested:
            return
        shards = parts(session, run_id)
        shard = next((part for part in shards if part.position == position), None)
        node = owner(session)
        if (not shard or shard.state != "QUEUED" or node != shard.node_id
                or not nodes.live(session.get(RunnerNode, node))
                or row.project_id not in runner_project_ids(session)):
            return
        try:
            snapshot = performance.snapshot_for(session, row)
            scenario = performance.Scenario.model_validate(row.scenario).model_dump()
            if row.approved_digest != performance.fingerprint(snapshot, row.scenario, row.node_count):
                raise ValueError("Stale approval")
            origin = snapshot.base_url.rstrip("/")
        except (DomainError, ValueError):
            settle(shard, "FAILED", {"reason": "APPROVAL_INVALID"}, "NOT_STARTED")
            finalize(row, shards)
            session.commit()
            return
        shard.state, shard.started_at = "RUNNING", utcnow()
        row.state = "RUNNING"
        scenario["min_rps"] *= shard.rate / scenario["rate"]
        scenario.update(rate=shard.rate, vus=shard.vus)
        session.commit()
    state, result, cleanup = perf_jobs.execute_runner(run_id, runner_id(run_id, position), origin, scenario)
    with get_sessionmaker()() as session:
        row = session.get(PerformanceRun, run_id, with_for_update=True)
        shards = parts(session, run_id)
        shard = shards[position]
        if shard.state == "RUNNING":
            if row.cancel_requested:
                state, result = "CANCELLED", {"reason": "CANCELLED"}
            settle(shard, state, result, cleanup)
        elif cleanup == "CLEAN" and shard.cleanup == "ERROR":
            shard.cleanup = cleanup
        finalize(row, shards)
        session.commit()


def cleanup_owned(run_id, position):
    client = None
    try:
        client = docker_client()
        return perf_jobs.remove_runner(client, runner_id(run_id, position))
    except (DockerException, RequestException):
        return False
    finally:
        if client is not None:
            client.close()


def reconcile(*, observer=False):
    with get_sessionmaker()() as session:
        # A general Worker can expire leases even when every dedicated node is down.
        # Only an authenticated owner may remove a container or dispatch its shard.
        node = None if observer else owner(session)
        if not observer and not node:
            return
        eligible = runner_project_ids(session)
        rows = list(session.scalars(select(PerformanceRun).where(
            PerformanceRun.node_count.is_not(None), PerformanceRun.project_id.in_(eligible),
            (PerformanceRun.state.in_(ACTIVE)) | (PerformanceRun.cleanup == "ERROR"),
        ).order_by(PerformanceRun.created_at).limit(25).with_for_update(skip_locked=True)))
        pending = []
        for row in rows:
            shards = parts(session, row.id)
            for shard in shards:
                if shard.state in ACTIVE and not nodes.live(session.get(RunnerNode, shard.node_id)):
                    cleanup = "ERROR" if shard.started_at else "NOT_STARTED"
                    settle(shard, "FAILED", {"reason": "RUNNER_LOST"}, cleanup)
                elif shard.state == "RUNNING" and shard.started_at < utcnow() - timedelta(
                    seconds=row.scenario["seconds"] + 25,
                ):
                    settle(shard, "TIMEOUT", {"reason": "RUNNER_TIMEOUT"}, "ERROR")
                if node and shard.node_id == node:
                    if shard.cleanup == "ERROR" and cleanup_owned(row.id, shard.position):
                        shard.cleanup = "CLEAN"
                    if shard.state == "QUEUED":
                        pending.append(shard)
            finalize(row, shards)
        session.commit()
        for shard in pending:
            dispatch(shard)
