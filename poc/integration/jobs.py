"""Persistent local queue for approved POC-09 workflow tasks."""

import hashlib
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Event

from integration.contracts import Approval, StartRequest

POC = Path(__file__).resolve().parents[1]
ROOT = POC.parent
DATA = Path(os.environ.get("JAYTESTPILOT_INTEGRATION_DIR", ROOT / "artifacts/integration"))
BENCHMARK = ROOT / "artifacts/runs/run_20261206T061054Z_49adc3"
TERMINAL = {"succeeded", "failed", "cancelled", "timed_out"}


class JobConflict(Exception):
    pass


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    DATA.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATA / "jobs.sqlite", timeout=10)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    task_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, script TEXT NOT NULL,
                    checkpoint TEXT NOT NULL, status TEXT NOT NULL, timeout_seconds INTEGER,
                    run_id TEXT, error TEXT
                )
                """)
            yield connection
    finally:
        connection.close()


def get_job(connection: sqlite3.Connection, task_id: str) -> sqlite3.Row:
    row = connection.execute("SELECT * FROM jobs WHERE task_id = ?", (task_id,)).fetchone()
    if row is None:
        raise KeyError("Unknown task ID")
    return row


def public_job(row: sqlite3.Row) -> dict:
    return {
        key: row[key] for key in ("task_id", "sha256", "status", "timeout_seconds", "run_id", "error")
    }


def workflow_command(checkpoint: str, *arguments: str) -> list[str]:
    return [sys.executable, "-m", "workflow", "--db", checkpoint, *arguments]


def generate() -> dict:
    checkpoint = str(DATA / f"workflow-{uuid.uuid4().hex}.sqlite")
    result = subprocess.run(
        workflow_command(checkpoint, "start", str(BENCHMARK)), cwd=POC, capture_output=True,
        encoding="utf-8", check=False, timeout=45,
    )
    if result.returncode:
        raise RuntimeError("Workflow generation failed")
    review = json.loads(result.stdout)["review"]
    with database() as connection:
        connection.execute(
            "INSERT INTO jobs (task_id, sha256, script, checkpoint, status) VALUES (?, ?, ?, ?, 'awaiting_approval')",
            (review["task_id"], review["sha256"], review["script"], checkpoint),
        )
        return public_job(get_job(connection, review["task_id"]))


def grant(approval: Approval) -> dict:
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = get_job(connection, approval.task_id)
        script_hash = hashlib.sha256(Path(row["script"]).read_bytes()).hexdigest()
        if row["status"] != "awaiting_approval" or approval.sha256 != row["sha256"] or script_hash != approval.sha256:
            raise JobConflict("Approval requires the current script digest and a waiting task")
        connection.execute("UPDATE jobs SET status='approved' WHERE task_id=?", (approval.task_id,))
        return public_job(get_job(connection, approval.task_id))


def submit(request: StartRequest) -> dict:
    with database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = get_job(connection, request.task_id)
        if row["status"] == "awaiting_approval":
            raise JobConflict("Approve this generated script from the local operator CLI first")
        if row["status"] == "approved":
            connection.execute(
                "UPDATE jobs SET status='queued', timeout_seconds=? WHERE task_id=?",
                (request.timeout_seconds, request.task_id),
            )
        return public_job(get_job(connection, request.task_id))


def cancel(task_id: str) -> dict:
    with database() as connection:
        connection.execute("""
            UPDATE jobs SET status = CASE
                WHEN status='running' THEN 'cancelling'
                WHEN status IN ('queued','awaiting_approval','approved') THEN 'cancelled'
                ELSE status END
            WHERE task_id=?
            """, (task_id,))
        return public_job(get_job(connection, task_id))


def finish(task_id: str, status: str, run_id: str | None = None, error: str | None = None) -> None:
    with database() as connection:
        connection.execute("""
            UPDATE jobs SET status=CASE WHEN status='cancelling' THEN 'cancelled' ELSE ? END,
                run_id=?, error=CASE WHEN status='cancelling' THEN NULL ELSE ? END
            WHERE task_id=? AND status IN ('running','cancelling')
            """, (status, run_id, error, task_id))


def stop_process(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "posix":
        os.killpg(process.pid, signal.SIGTERM)
    else:
        process.terminate()
    try:
        process.wait(timeout=8)
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()
        process.wait()


def execute(row: sqlite3.Row, stop: Event) -> None:
    task_id = row["task_id"]
    log = DATA / f"{task_id}.json"
    deadline = time.monotonic() + row["timeout_seconds"]
    with log.open("wb") as handle:
        with subprocess.Popen(
            workflow_command(row["checkpoint"], "approve", task_id, "--sha256", row["sha256"]),
            cwd=POC, stdout=handle, start_new_session=os.name == "posix",
            stderr=subprocess.STDOUT,
        ) as process:
            while process.poll() is None:
                with database() as connection:
                    cancelled = get_job(connection, task_id)["status"] == "cancelling"
                if cancelled or stop.is_set():
                    stop_process(process)
                    finish(task_id, "cancelled")
                    return
                if time.monotonic() >= deadline:
                    stop_process(process)
                    finish(task_id, "timed_out", error="Workflow exceeded the requested execution time")
                    return
                stop.wait(0.1)
    try:
        result = json.loads(log.read_text("utf-8")).get("result") or {}
    except json.JSONDecodeError:
        result = {}
    if process.returncode == 0 and result.get("status") == "passed":
        finish(task_id, "succeeded", result["run_id"])
    else:
        finish(task_id, "failed", result.get("run_id"), "Workflow or browser execution failed")


def worker(stop: Event) -> None:
    while not stop.is_set():
        with database() as connection:
            row = connection.execute("""
                UPDATE jobs SET status='running' WHERE task_id=(
                    SELECT task_id FROM jobs WHERE status='queued' ORDER BY rowid LIMIT 1
                ) RETURNING *
                """).fetchone()
        if row is None:
            stop.wait(0.1)
            continue
        try:
            execute(row, stop)
        except (OSError, ValueError, sqlite3.Error, KeyError):
            finish(row["task_id"], "failed", error="Workflow worker could not complete the run")
