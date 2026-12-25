import json
from types import SimpleNamespace

import pytest


def test_no_key(monkeypatch, tmp_path):
    import os

    if not os.environ.get("LOCALAPPDATA"):
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("JayTestPilot_MODEL_SECRETS", raising=False)
    import agent

    with pytest.raises(RuntimeError, match="missing"):
        agent.run()


def test_agent_reconciliation(monkeypatch, tmp_path):
    import os

    if not os.environ.get("LOCALAPPDATA"):
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    import agent

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(agent, "ROOT", tmp_path)
    monkeypatch.setattr(
        agent, "state", {"live": "test", "livetask": "task", "org": "org"}
    )
    monkeypatch.setattr(agent, "provider", lambda path: {"data": [{"id": agent.MODEL}]})
    balances = iter(["1", "0.99985920", "0.99985920"])
    monkeypatch.setattr(agent, "balance", lambda: {"CNY": next(balances)})
    invoked = []

    def call(method, path, *args, **kwargs):
        if method == "POST":
            invoked.append(path)
            result = {
                "answer": "fixture",
                "status": "SUCCEEDED",
                "replay": False,
                "usage_id": "test",
            }
        elif path.startswith("/model-calls"):
            result = {
                "items": [
                    {
                        "id": "test",
                        "usage": {
                            "cached_input": 40,
                            "uncached_input": 60,
                            "output": 20,
                        },
                    }
                ]
            }
        else:
            result = {"items": []}
        return SimpleNamespace(
            json=lambda: result,
            request=SimpleNamespace(body=b"fixture"),
            status_code=200,
            raise_for_status=lambda: None,
        )

    monkeypatch.setattr(agent, "call", call)
    agent.run()
    report = json.loads(
        (tmp_path / "artifacts/p703" / agent.KEY / "report.json").read_text()
    )
    assert report["estimate_cny"]["off_peak"] == "0.0001408"
    assert report["window_delta"]["CNY"] == "0.00014080"
    assert report["status"] == "GENERATED_BILL_UNCONFIRMED"
    with pytest.raises(FileExistsError):
        agent.run()
    assert invoked == ["/model-executions"]
