from pathlib import Path

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from workflow import build_graph, digest, state_report


@pytest.fixture
def review_ready(tmp_path: Path) -> tuple[Path, Path, dict]:
    db = tmp_path / "checkpoint.sqlite"
    script = tmp_path / "test_generated_login.py"
    script.write_text("def test_example():\n    assert True\n", encoding="utf-8")
    config = {"configurable": {"thread_id": "test-task"}}
    with SqliteSaver.from_conn_string(str(db)) as saver:
        graph = build_graph(saver)
        graph.update_state(config, {
            "task_id": "test-task", "work_dir": str(tmp_path), "revision": 1,
            "script": str(script), "sha256": digest(script),
        }, as_node="check_script")
        graph.invoke(None, config)
        assert state_report(graph.get_state(config))["status"] == "awaiting_review"
        assert not list(tmp_path.glob("attempt-*"))
    return db, script, config


def test_approval_reopens_sqlite_before_running(review_ready: tuple[Path, Path, dict]) -> None:
    db, script, config = review_ready
    calls = []

    def runner(staged: Path, console: Path) -> dict:
        calls.append((staged.read_bytes(), console.name))
        return {"exit_code": 0}

    with SqliteSaver.from_conn_string(str(db)) as saver:
        graph = build_graph(saver, runner, lambda state: {"result": {"status": "passed"}})
        assert state_report(graph.get_state(config))["review"]["sha256"] == digest(script)
        graph.invoke(Command(resume={"decision": "approve", "sha256": digest(script)}), config)
        report = state_report(graph.get_state(config))
        assert report["status"] == "finished"
        assert report["result"]["status"] == "passed"
    assert calls == [(script.read_bytes(), "runner.log")]


def test_edited_script_blocks_runner_and_can_retry(review_ready: tuple[Path, Path, dict]) -> None:
    db, script, config = review_ready
    original = script.read_bytes()
    approved = digest(script)
    script.write_bytes(original + b"\n# edited\n")
    with SqliteSaver.from_conn_string(str(db)) as saver:
        graph = build_graph(saver, lambda *_: {"exit_code": 0}, lambda state: {"result": {"status": "passed"}})
        with pytest.raises(ValueError, match="Approved script changed"):
            graph.invoke(Command(resume={"decision": "approve", "sha256": approved}), config)
        report = state_report(graph.get_state(config))
        assert report["status"] == "error"
        assert report["errors"][0]["node"] == "run_test"
        assert not list(script.parent.glob("attempt-*"))

    script.write_bytes(original)
    with SqliteSaver.from_conn_string(str(db)) as saver:
        graph = build_graph(saver, lambda *_: {"exit_code": 0}, lambda state: {"result": {"status": "passed"}})
        graph.invoke(None, config)
        report = state_report(graph.get_state(config))
        assert report["status"] == "finished"
        assert report["reviews"] == [{"decision": "approve", "revision": 1, "sha256": approved}]
