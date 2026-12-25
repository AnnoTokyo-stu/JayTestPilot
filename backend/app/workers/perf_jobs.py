"""Run approved load scripts in a dedicated synthetic network and retain a bounded summary."""

import json
import logging
import time
from datetime import timedelta
from pathlib import Path

from docker.errors import DockerException, NotFound
from docker.types import LogConfig
from requests.exceptions import RequestException
from sqlalchemy import or_, select

from app import performance
from app.core.config import get_settings
from app.core.errors import DomainError
from app.db import get_sessionmaker, utcnow
from app.models import PerformanceRun
from app.security import targets
from app.security.access import runner_can_claim, runner_project_ids
from app.workers import perf_metrics
from app.workers.api_runner import docker_client, launch
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)
LABEL = "jaytestpilot.performance_run"


def name(run_id: str) -> str:
    return f"jaytestpilot-{run_id}"


def remove_runner(client, run_id: str) -> bool:
    try:
        runner = client.containers.get(name(run_id))
        if runner.labels.get(LABEL) != run_id:
            logger.error("performance_runner_ownership_mismatch", extra={"run_id": run_id})
            return False
        runner.remove(force=True)
        return True
    except NotFound:
        return True
    except (DockerException, RequestException):
        logger.warning("performance_runner_cleanup_failed", extra={"run_id": run_id})
        return False


def create_runner(client, run_id: str, origin: str, config: dict):
    settings = get_settings()
    network_name = targets.network(origin)
    network = client.networks.get(network_name)
    if network.attrs.get("Internal") is not True:
        raise DockerException("Performance test network must be internal")
    if config["engine"] == "jmeter":
        from app.workers import native_jobs

        return native_jobs.create_runner(client, run_id, {"kind": "jmeter", "origin": origin})
    image = settings.perf_runner_image
    options = {"command": ["run", "--log-format", "raw", "--quiet", "--no-color",
                           "--no-usage-report", "/opt/jtp-perf.js"]}
    if config["engine"] in {"generic", "locust"}:
        image = perf_metrics.LOCUST_IMAGE
        script = Path(__file__).with_name("load_script.txt").read_text()
        options = {"entrypoint": ["python", "-c", script], "command": []}
    return client.containers.create(
        image, **options, use_config_proxy=False,
        name=name(run_id), labels={LABEL: run_id}, network=network_name,
        environment={"JTP_ORIGIN": origin, "JTP_SCENARIO": json.dumps(config)},
        user="12345:12345", detach=True, read_only=True, init=True,
        cap_drop=["ALL"], security_opt=["no-new-privileges:true"],
        pids_limit=64, nano_cpus=1_000_000_000, mem_limit="256m", memswap_limit="256m",
        tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=8m"},
        log_config=LogConfig(
            type="local", config={"max-size": "1m", "max-file": "1", "compress": "false"},
        ),
    )


def start_runner(runner, origin, config):
    if config["engine"] != "jmeter":
        runner.start()
        return
    rate = config["rate"]
    vus = max(i for i in range(1, config["vus"] + 1) if rate % i == 0)
    plan = Path(__file__).with_name("load_plan.jmx").read_text().format(
        loops=rate * config["seconds"] // vus, vus=vus, interval=1000 * vus // rate,
    )
    data = {"kind": "jmeter", "source": plan, "origin": origin}
    launch(runner, json.dumps(data).encode() + b"\n")


def watch(runner, run_id: str, config) -> tuple[str, dict]:
    started = time.monotonic()
    deadline = started + config["seconds"] + 18
    curve = []
    while time.monotonic() < deadline:
        runner.reload()
        if runner.status in {"exited", "dead"}:
            points = perf_metrics.samples(runner, config["engine"])
            state, result = perf_metrics.evaluate(config, points, runner.attrs["State"]["ExitCode"])
            return state, {**result, "resources": curve}
        with get_sessionmaker()() as session:
            row = session.get(PerformanceRun, run_id)
            if row is None or row.cancel_requested or row.state != "RUNNING":
                return "CANCELLED", {"reason": "CANCELLED", "resources": curve}
            elapsed = time.monotonic() - started
            if elapsed >= len(curve) * 0.75:
                try:
                    curve.append(perf_metrics.observe(session, row, runner, elapsed))
                except (DockerException, RequestException):
                    curve.append({"elapsed_ms": round(elapsed * 1000), "unavailable": True})
        time.sleep(0.25)
    return "TIMEOUT", {"reason": "RUNNER_TIMEOUT", "resources": curve}


def execute_runner(run_id, container_id, origin, scenario):
    client = None
    cleaned = False
    try:
        client = docker_client()
        runner = create_runner(client, container_id, origin, scenario)
        start_runner(runner, origin, scenario)
        state, result = watch(runner, run_id, scenario)
    except (DomainError, DockerException, RequestException, ValueError, KeyError, TypeError):
        logger.exception("performance_runner_failed", extra={"run_id": run_id})
        state, result = "FAILED", {"reason": "RUNNER_FAILED"}
    finally:
        if client is not None:
            try:
                cleaned = remove_runner(client, container_id)
            finally:
                client.close()
    return state, result, "CLEAN" if cleaned else "ERROR"


@celery_app.task(name="JayTestPilot.run_performance", time_limit=100)
def run_performance(run_id: str):
    with get_sessionmaker()() as session:
        row = session.get(PerformanceRun, run_id, with_for_update=True)
        if (not row or row.node_count or row.state != "QUEUED"
                or not runner_can_claim(session, row.project_id)):
            return
        try:
            snapshot = performance.snapshot_for(session, row)
            scenario = performance.Scenario.model_validate(row.scenario).model_dump()
            if row.approved_digest != performance.fingerprint(snapshot, row.scenario):
                raise ValueError("Stale approval")
            origin = snapshot.base_url.rstrip("/")
        except (DomainError, ValueError):
            performance.finish(row, "FAILED", {"reason": "APPROVAL_INVALID"}, "NOT_STARTED")
            session.commit()
            return
        row.state = "RUNNING"
        session.commit()
    state, result, cleanup = execute_runner(run_id, run_id, origin, scenario)
    with get_sessionmaker()() as session:
        row = session.get(PerformanceRun, run_id, with_for_update=True)
        if row and row.state == "RUNNING":
            if row.cancel_requested:
                state, result = "CANCELLED", {"reason": "CANCELLED"}
            performance.finish(row, state, result, cleanup)
            session.commit()


def dispatch(run_id: str) -> None:
    try:
        run_performance.apply_async(args=[run_id], retry=False)
    except Exception:  # noqa: BLE001 - reconciliation retries broker failures
        logger.warning("performance_dispatch_unavailable", extra={"run_id": run_id})


def reconcile() -> None:
    expired = utcnow() - timedelta(seconds=110)
    with get_sessionmaker()() as session:
        allowed_projects = runner_project_ids(session)
        pending = session.scalars(select(PerformanceRun.id).where(
            PerformanceRun.state == "QUEUED", PerformanceRun.node_count.is_(None),
            PerformanceRun.project_id.in_(allowed_projects),
        ).limit(10)).all()
        stale = session.scalars(select(PerformanceRun).where(
            PerformanceRun.project_id.in_(allowed_projects), PerformanceRun.node_count.is_(None),
            or_(
                PerformanceRun.cleanup == "ERROR",
                (PerformanceRun.state == "RUNNING") & (PerformanceRun.updated_at < expired),
            ),
        ).limit(10).with_for_update(skip_locked=True)).all()
        if stale:
            client = None
            try:
                client = docker_client()
                for row in stale:
                    if remove_runner(client, row.id):
                        if row.state == "RUNNING":
                            state = "CANCELLED" if row.cancel_requested else "TIMEOUT"
                            performance.finish(row, state, {"reason": state}, "CLEAN")
                        else:
                            row.cleanup = "CLEAN"
                session.commit()
            except (DockerException, RequestException):
                logger.warning("performance_reconciliation_unavailable")
            finally:
                if client is not None:
                    client.close()
    for run_id in pending:
        dispatch(run_id)
