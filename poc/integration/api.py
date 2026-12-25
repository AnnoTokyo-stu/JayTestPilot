"""Loopback FastAPI backend and the separate local approval command."""

import argparse
import json
import sqlite3
import subprocess
from contextlib import asynccontextmanager, closing
from threading import Event, Thread
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query

from integration import jobs, public_evidence
from integration.contracts import Approval, LocatorRequest, ProjectRequest, StartRequest, TaskID

PORT = 8765
PROJECT = {
    "project_id": "jaytestpilot", "name": "JayTestPilot",
    "scenario": "Synthetic account login on local Juice Shop 20.5.0",
    "benchmark_run_id": jobs.BENCHMARK.name,
}


@asynccontextmanager
async def lifespan(app: FastAPI):
    jobs.DATA.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(jobs.DATA / "worker.lock", timeout=1)) as guard:
        guard.execute("BEGIN IMMEDIATE")
        with jobs.database() as connection:
            connection.execute("""
                UPDATE jobs SET status=CASE WHEN status='cancelling' THEN 'cancelled' ELSE 'failed' END,
                    error='Previous API process stopped before completing the run'
                WHERE status IN ('running','cancelling')
                """)
        stop = Event()
        thread = Thread(target=jobs.worker, args=(stop,), name="poc-test-worker")
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join()


app = FastAPI(title="JayTestPilot POC", lifespan=lifespan)


@app.get("/v1/projects")
def list_projects() -> dict:
    return {"projects": [PROJECT]}


@app.get("/v1/project")
def get_project_context(query: Annotated[ProjectRequest, Query()]) -> dict:
    return PROJECT


@app.get("/v1/snapshot")
def inspect_page(query: Annotated[ProjectRequest, Query()]) -> dict:
    try:
        return public_evidence.snapshot(jobs.BENCHMARK)
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "Login snapshot evidence is unavailable") from exc


@app.get("/v1/locators")
def suggest_locators(query: Annotated[LocatorRequest, Query()]) -> dict:
    try:
        return public_evidence.locators(jobs.BENCHMARK, query.target)
    except (OSError, ValueError) as exc:
        raise HTTPException(503, "Verified Locator evidence is unavailable") from exc


@app.post("/v1/scripts", status_code=201)
def generate_ui_script(request: ProjectRequest) -> dict:
    try:
        return jobs.generate()
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(504, "Script generation timed out") from exc
    except (RuntimeError, OSError, ValueError) as exc:
        raise HTTPException(503, "Workflow generation is unavailable") from exc


@app.post("/v1/runs", status_code=202)
def start_test_run(request: StartRequest) -> dict:
    try:
        return jobs.submit(request)
    except KeyError as exc:
        raise HTTPException(404, "Unknown task ID") from exc
    except jobs.JobConflict as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/v1/runs/{task_id}")
def get_task_status(task_id: TaskID) -> dict:
    try:
        with jobs.database() as connection:
            return jobs.public_job(jobs.get_job(connection, task_id))
    except KeyError as exc:
        raise HTTPException(404, "Unknown task ID") from exc


@app.get("/v1/runs/{task_id}/result")
def get_test_result(task_id: TaskID) -> dict:
    status = get_task_status(task_id)
    if status["status"] not in jobs.TERMINAL:
        raise HTTPException(409, "Task result is not ready")
    run_id = status["run_id"]
    if run_id:
        path = jobs.ROOT / "artifacts/runs" / run_id / "summary.json"
        try:
            counts = public_evidence.run_counts(path)
        except (KeyError, OSError, ValueError) as exc:
            raise HTTPException(503, "Verified run summary is unavailable") from exc
        status["summary"] = {
            **counts, "evidence": f"artifacts/runs/{run_id}",
        }
    return status


@app.post("/v1/runs/{task_id}/cancel", status_code=202)
def cancel_test_run(task_id: TaskID) -> dict:
    try:
        return jobs.cancel(task_id)
    except KeyError as exc:
        raise HTTPException(404, "Unknown task ID") from exc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="action", required=True)
    review = subcommands.add_parser("review")
    review.add_argument("task_id")
    approve = subcommands.add_parser("approve")
    approve.add_argument("task_id")
    approve.add_argument("sha256")
    args = parser.parse_args()
    try:
        if args.action == "approve":
            result = jobs.grant(Approval(task_id=args.task_id, sha256=args.sha256))
        else:
            with jobs.database() as connection:
                row = jobs.get_job(connection, args.task_id)
                result = {**jobs.public_job(row), "script": row["script"]}
        print(json.dumps(result, indent=2))
    except (KeyError, ValueError, jobs.JobConflict, OSError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
