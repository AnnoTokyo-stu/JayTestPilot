"""One reviewed native import per ephemeral, resource-limited container."""

import csv
import hashlib
import io
import json
import logging
import math
import os
import time
from datetime import timedelta

from docker.errors import DockerException
from docker.types import LogConfig
from requests.exceptions import RequestException
from sqlalchemy import select

from app import services
from app.core.config import get_settings
from app.core.errors import DomainError
from app.db import get_sessionmaker, utcnow
from app.models import CompatibilityRun
from app.native_inputs import JMETER_LIBS, NativeInput
from app.security import targets
from app.security.access import runner_can_claim, runner_project_ids
from app.workers import api_runner, perf_jobs
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)


def summarize(jtl, expected):
    rows = list(csv.DictReader(io.StringIO(jtl)))
    if not rows:
        raise ValueError("No samples")
    elapsed = sorted(int(row["elapsed"]) for row in rows)
    start = min(int(row["timeStamp"]) for row in rows)
    end = max(int(row["timeStamp"]) + int(row["elapsed"]) for row in rows)
    failures = sum(row["success"] != "true" for row in rows)
    return {
        "samples": len(rows), "failed": failures, "expected": expected,
        "requests_per_second": round(1000 * len(rows) / max(1, end - start), 3),
        "error_rate": failures / len(rows),
        **{f"p{p}_ms": elapsed[math.ceil(p * len(rows) / 100) - 1] for p in (50, 95, 99)},
    }


def create_runner(client, run_id, payload, *, label=perf_jobs.LABEL):
    network = client.networks.get(targets.network(payload["origin"]))
    if network.attrs.get("Internal") is not True:
        raise ValueError("Internal network required")
    image = get_settings().postman_runner_image if payload["kind"] == "postman" else get_settings().jmeter_runner_image
    options = {}
    if payload["kind"] == "jmeter":
        verify = ("actual=$(cd /opt/jmeter && sha256sum bin/ApacheJMeter.jar lib/*.jar lib/ext/*.jar | sha256sum); "
                  f'test "$actual" = "{JMETER_LIBS}  -" && exec node /opt/runner.cjs')
        options["entrypoint"] = ["/bin/sh", "-c", verify]
    return client.containers.create(
        image, **options, network=network.name, name=perf_jobs.name(run_id),
        use_config_proxy=False, labels={label: run_id}, stdin_open=True, detach=True, init=True, read_only=True,
        user="10004:10004", cap_drop=["ALL"], security_opt=["no-new-privileges:true"],
        pids_limit=96, nano_cpus=1_000_000_000, mem_limit="512m", memswap_limit="512m",
        tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=32m,mode=1777"},
        log_config=LogConfig(type="local", config={"max-size": "1m", "max-file": "1", "compress": "false"}),
    )


def execute(client, run_id, payload, timeout):
    runner = create_runner(client, run_id, payload)
    api_runner.launch(runner, json.dumps(payload).encode() + b"\n")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with get_sessionmaker()() as session:
            row = session.get(CompatibilityRun, run_id)
            if row.cancel_requested or row.state != "RUNNING":
                return "CANCELLED", {}, {}
        runner.reload()
        if runner.status in {"exited", "dead"}:
            raw = runner.logs(stdout=True, stderr=False)
            if runner.attrs["State"]["ExitCode"] or not raw.startswith(b"JTP_RESULT "):
                raise ValueError("Native runner failed")
            result = json.loads(raw.removeprefix(b"JTP_RESULT "))
            files = {}
            if payload["kind"] == "jmeter":
                files["jtl"] = result["jtl"].encode()
                result = summarize(result["jtl"], payload["expected"])
            failed = result["failed"] or result["samples"] != result.get("expected", result["samples"])
            return "FAILED" if failed else "SUCCEEDED", result, files
        time.sleep(0.2)
    return "TIMEOUT", {}, {}


def record(session, row, state, result, files, clean):
    from app.api.compatibility import Evidence, finish

    if row.cancel_requested:
        state = "CANCELLED"
    row.cleanup = "CLEAN" if clean else "ERROR"
    session.flush()
    files["report"] = json.dumps({"run_id": row.id, "state": state, **result}).encode()
    files["log"] = f"{row.parameters['kind']} {state} cleanup={row.cleanup}\n".encode()
    evidence = Evidence(state=state, attachments={
        name: hashlib.sha256(content).hexdigest() for name, content in files.items()
    })
    finish(session, row.project_id, row.id, evidence, files)


def bind_secrets(payload):
    for name in payload.pop("secret_names", []):
        key = targets.credential(payload["origin"])
        if not key or not os.getenv(key):
            raise ValueError("Missing runtime credential")
        payload["environment"]["values"].append({"key": name, "value": os.environ[key]})


@celery_app.task(name="JayTestPilot.native_import", time_limit=100)
def run_native(run_id):
    from app.api.compatibility import Draft, checked, claim

    with get_sessionmaker()() as session:
        row = session.get(CompatibilityRun, run_id, with_for_update=True)
        if not row or row.state != "QUEUED" or not runner_can_claim(session, row.project_id):
            return
        try:
            data = NativeInput.model_validate(row.inputs)
            env = services.get_environment(session, data.environment_id, project_id=row.project_id)
            payload = checked(data, env)
            bind_secrets(payload)
            claim(session, run_id, Draft(**data.manifest()))
        except (DomainError, ValueError):
            row.state, row.cleanup = "FAILED", "NOT_STARTED"
            session.commit()
            return
        session.commit()
    client = None
    clean = False
    try:
        client = api_runner.docker_client()
        state, result, files = execute(client, run_id, payload, data.timeout)
    except (DomainError, DockerException, RequestException, ValueError, KeyError, TypeError, OSError):
        state, result, files = "FAILED", {"reason": "NATIVE_RUNNER_ERROR"}, {}
    finally:
        if client:
            clean = perf_jobs.remove_runner(client, run_id)
            client.close()
    with get_sessionmaker()() as session:
        row = session.get(CompatibilityRun, run_id, with_for_update=True)
        if row.state == "RUNNING":
            record(session, row, state, result, files, clean)
            session.commit()


def dispatch(run_id):
    try:
        run_native.apply_async(args=[run_id], retry=False)
    except Exception:
        logger.warning("native_dispatch_pending", extra={"run_id": run_id})


def reconcile():
    with get_sessionmaker()() as session:
        allowed = CompatibilityRun.project_id.in_(runner_project_ids(session))
        pending = session.scalars(select(CompatibilityRun.id).where(
            allowed, CompatibilityRun.state == "QUEUED",
        ).limit(10)).all()
        stale = session.scalars(select(CompatibilityRun).where(
            allowed, (CompatibilityRun.cleanup == "ERROR") |
            ((CompatibilityRun.state == "RUNNING") & (CompatibilityRun.updated_at < utcnow() - timedelta(seconds=110))),
        ).with_for_update(skip_locked=True).limit(10)).all()
        for row in stale:
            client = api_runner.docker_client()
            try:
                clean = perf_jobs.remove_runner(client, row.id)
            finally:
                client.close()
            if row.state == "RUNNING":
                record(session, row, "TIMEOUT", {"reason": "WORKER_LOST"}, {}, clean)
            elif clean:
                row.cleanup = "CLEAN"
        session.commit()
    for run_id in pending:
        dispatch(run_id)
