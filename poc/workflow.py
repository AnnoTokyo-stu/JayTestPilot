"""POC-08: review and execute a generated login test with a durable workflow."""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import uuid
from collections.abc import Callable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import TypeAdapter

from browsers.locators import Recommendation
from browsers.snapshot import PageSnapshot
from codegen.generate import render
from test_ir import LoginIR

POC = Path(__file__).resolve().parent
ROOT = POC.parent
DEFAULT_DB = ROOT / "artifacts/workflows/checkpoints.sqlite"
RUN_ID = re.compile(r"run_\d{8}T\d{6}Z_[a-f0-9]{6}")
ROUNDS = TypeAdapter(list[Recommendation])


class WorkflowState(TypedDict, total=False):
    task_id: str
    work_dir: str
    locator_run: str
    purpose: str | None
    revision: int
    snapshots: list[str]
    rounds: list[list[dict]]
    ir: dict
    script: str
    sha256: str
    approved_sha256: str
    reviews: list[dict]
    execution: dict
    result: dict


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_context(state: WorkflowState) -> dict:
    source = Path(state["locator_run"])
    if not RUN_ID.fullmatch(source.name):
        raise ValueError("Locator evidence must identify a benchmark run")
    return {"locator_run": str(source.resolve())}


def load_snapshots(state: WorkflowState) -> dict:
    source = Path(state["locator_run"])
    paths = []
    for index in range(1, 6):
        path = source / "snapshot" / f"{index}_login.json"
        snapshot = PageSnapshot.model_validate_json(path.read_text(encoding="utf-8"))
        if snapshot.run_id != source.name or snapshot.page_id != f"{index}_login" or not snapshot.url.endswith("#/login"):
            raise ValueError(f"Login snapshot does not identify benchmark round {index}")
        paths.append(str(path))
    return {"snapshots": paths}


def load_locators(state: WorkflowState) -> dict:
    source = Path(state["locator_run"])
    rounds = []
    for index, snapshot_path in enumerate(state["snapshots"], start=1):
        snapshot = PageSnapshot.model_validate_json(Path(snapshot_path).read_text(encoding="utf-8"))
        ids = {element.element_id for element in snapshot.elements}
        results = ROUNDS.validate_json((source / f"locator-round-{index}.json").read_text("utf-8"))
        login_results = [item for item in results if item.target in {"email", "password", "login_button"}]
        if any(
            not set(candidate.matched_element_ids) <= ids
            for item in login_results for candidate in item.candidates
        ):
            raise ValueError(f"Locator evidence does not match login snapshot {index}")
        rounds.append([item.model_dump() for item in login_results])
    return {"rounds": rounds}


def build_ir(state: WorkflowState) -> dict:
    raw = json.loads((POC / "codegen/login.json").read_text(encoding="utf-8"))
    if state.get("purpose") is not None:
        raw["purpose"] = state["purpose"]
    return {"ir": LoginIR.model_validate(raw).model_dump()}


def generate_script(state: WorkflowState) -> dict:
    directory = Path(state["work_dir"]) / f"revision-{state['revision']}"
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / "test_generated_login.py"
    rounds = [ROUNDS.validate_python(round_) for round_ in state["rounds"]]
    source = render(LoginIR.model_validate(state["ir"]), rounds)
    script.write_bytes(source.encode("utf-8"))
    return {"script": str(script), "sha256": digest(script)}


def check_script(state: WorkflowState) -> dict:
    if digest(Path(state["script"])) != state["sha256"]:
        raise ValueError("Generated script changed before static checks")
    checks = (
        ["ruff", "check", "--config", "pyproject.toml", state["script"]],
        ["pytest", "-c", "pyproject.toml", "--collect-only", "-q", state["script"]],
    )
    test_log = Path(state["script"]).with_name("static-checks.log")
    with test_log.open("wb") as handle:
        for command in checks:
            result = subprocess.run(
                [sys.executable, "-m", *command], cwd=POC,
                stdout=handle, stderr=subprocess.STDOUT, check=False,
            )
            if result.returncode:
                raise RuntimeError(f"{command[0]} exited {result.returncode}; see {test_log}")
    return {}


def review(state: WorkflowState) -> Command[Literal["run_test", "build_ir"]]:
    response = interrupt({
        "task_id": state["task_id"],
        "revision": state["revision"],
        "script": state["script"],
        "sha256": state["sha256"],
    })
    if response["sha256"] != state["sha256"]:
        raise ValueError("Review must reference the current script SHA-256")
    decision = response["decision"]
    reviews = [*state.get("reviews", []), {
        "decision": decision, "revision": state["revision"], "sha256": state["sha256"],
    }]
    if decision == "approve":
        return Command(update={"approved_sha256": state["sha256"], "reviews": reviews}, goto="run_test")
    if decision == "revise" and response.get("purpose", "").strip():
        return Command(
            update={"purpose": response["purpose"], "revision": state["revision"] + 1, "reviews": reviews},
            goto="build_ir",
        )
    raise ValueError("Expected approve or revise with a non-empty purpose")


def docker_runner(script: Path, console: Path) -> dict:
    with console.open("wb") as handle:
        result = subprocess.run(
            ["bash", str(ROOT / "scripts/run_docker_poc.sh"), str(script)],
            cwd=ROOT, stdout=handle, stderr=subprocess.STDOUT, check=False,
        )
    for line in console.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("Evidence: "):
            run_id = Path(line.removeprefix("Evidence: ")).name
            if RUN_ID.fullmatch(run_id):
                return {"run_id": run_id, "exit_code": result.returncode, "console": str(console)}
    raise RuntimeError(f"Runner exited {result.returncode} without a run_id; see {console}")


def collect_evidence(state: WorkflowState) -> dict:
    execution = state["execution"]
    directory = ROOT / "artifacts/runs" / execution["run_id"]
    summary_path = directory / "summary.json"
    if not summary_path.is_file():
        raise RuntimeError(f"Runner exited {execution['exit_code']} without a summary; see {execution['console']}")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    if summary["run_id"] != execution["run_id"] or summary["total"] != 1:
        raise ValueError(f"Unexpected Runner summary in {summary_path}")
    passed = execution["exit_code"] == 0 and summary["passed"] == 1
    return {"result": {
        **execution, "status": "passed" if passed else "failed",
        "summary": str(summary_path), "cases": summary["cases"],
    }}


def build_graph(
    saver: SqliteSaver,
    runner: Callable[[Path, Path], dict] = docker_runner,
    collect: Callable[[WorkflowState], dict] = collect_evidence,
):
    def run_test(state: WorkflowState) -> dict:
        script = Path(state["script"])
        source = script.read_bytes()
        if hashlib.sha256(source).hexdigest() != state["approved_sha256"]:
            raise ValueError("Approved script changed on disk. Restore the reviewed bytes before retrying.")
        attempt = Path(state["work_dir"]) / f"attempt-{uuid.uuid4().hex[:12]}"
        attempt.mkdir()
        staged = attempt / script.name
        staged.write_bytes(source)
        execution = runner(staged, attempt / "runner.log")
        if execution["exit_code"] != 0 and not (ROOT / "artifacts/runs" / execution["run_id"] / "summary.json").is_file():
            raise RuntimeError(f"Runner exited {execution['exit_code']}; see {execution['console']}")
        return {"execution": execution}

    graph = StateGraph(WorkflowState)
    chain = [load_context, load_snapshots, load_locators, build_ir, generate_script, check_script, review]
    for node in chain:
        graph.add_node(node.__name__, node)
    graph.add_edge(START, chain[0].__name__)
    for first, second in zip(chain, chain[1:], strict=False):
        graph.add_edge(first.__name__, second.__name__)
    graph.add_node("run_test", run_test)
    graph.add_node("collect_evidence", collect)
    graph.add_edge("run_test", "collect_evidence")
    graph.add_edge("collect_evidence", END)
    return graph.compile(checkpointer=saver)


def state_report(snapshot) -> dict:
    values = snapshot.values
    details = [item.value for task in snapshot.tasks for item in task.interrupts]
    errors = [{"node": task.name, "error": task.error} for task in snapshot.tasks if task.error]
    return {
        "task_id": values.get("task_id"),
        "status": "awaiting_review" if details else "error" if errors else "pending" if snapshot.next else "finished",
        "next": snapshot.next,
        "review": details[0] if details else None,
        "errors": errors,
        "reviews": values.get("reviews", []),
        "result": values.get("result"),
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    commands = parser.add_subparsers(dest="action", required=True)
    start = commands.add_parser("start")
    start.add_argument("locator_run", type=Path)
    start.add_argument("--purpose")
    for action in ("status", "approve", "revise", "retry"):
        subparser = commands.add_parser(action)
        subparser.add_argument("task_id")
        if action in {"approve", "revise"}:
            subparser.add_argument("--sha256", required=True)
        if action == "revise":
            subparser.add_argument("--purpose", required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    os.environ["LANGCHAIN_TRACING_V2"] = "false"
    os.environ["LANGSMITH_TRACING"] = "false"
    if args.action == "start" and args.purpose is not None and not args.purpose.strip():
        raise ValueError("Purpose must not be empty")
    task_id = uuid.uuid4().hex if args.action == "start" else args.task_id
    if not re.fullmatch(r"[a-f0-9]{32}", task_id):
        raise ValueError("Expected a workflow task ID")
    db = args.db.resolve()
    db.parent.mkdir(parents=True, exist_ok=True)
    work_dir = db.parent / db.stem / task_id
    config = {"configurable": {"thread_id": task_id}}
    # A separate SQLite write lock serializes commands without blocking checkpoint writes.
    with (
        closing(sqlite3.connect(f"{db}.lock", timeout=2)) as guard,
        SqliteSaver.from_conn_string(str(db)) as saver,
    ):
        guard.execute("BEGIN IMMEDIATE")
        graph = build_graph(saver)
        if args.action == "start":
            work_dir.mkdir(parents=True)
            payload = {
                "task_id": task_id, "work_dir": str(work_dir), "locator_run": str(args.locator_run.resolve()),
                "purpose": args.purpose, "revision": 1,
            }
        else:
            current = state_report(graph.get_state(config))
            if current["task_id"] != task_id:
                raise ValueError(f"Unknown task {task_id}")
            if args.action == "status":
                print(json.dumps(current, ensure_ascii=False, indent=2))
                return 0
            if args.action == "retry":
                if current["status"] != "error":
                    raise ValueError("Retry requires a failed node")
                payload = None
            else:
                if not current["review"] or args.sha256 != current["review"]["sha256"]:
                    raise ValueError("Review requires the currently pending SHA-256")
                if args.action == "revise" and not args.purpose.strip():
                    raise ValueError("Revision purpose must not be empty")
                payload = Command(resume={
                    "decision": args.action, "sha256": args.sha256,
                    "purpose": getattr(args, "purpose", None),
                })
        error = None
        try:
            graph.invoke(payload, config, durability="sync")
        except (OSError, RuntimeError, ValueError) as exc:
            error = str(exc)
        report = state_report(graph.get_state(config))
        with (work_dir / "events.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "at": datetime.now(UTC).isoformat(), "action": args.action,
                "status": report["status"], "next": report["next"], "error": error,
            }, ensure_ascii=False) + "\n")
        print(json.dumps(report, ensure_ascii=False, indent=2, default=str))
        return int(error is not None or (report["result"] or {}).get("status") == "failed")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, sqlite3.Error) as exc:
        sys.exit(str(exc))
