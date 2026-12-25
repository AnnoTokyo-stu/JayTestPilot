import json
import os
from pathlib import Path

import pytest
from client import check


def test_order_mismatch():
    with pytest.raises(ValueError, match="299.*298"):
        check("Q17 TOTAL 298", "Q17 TOTAL 299")


@pytest.mark.skipif(not os.getenv("P708_RUNS"), reason="requires captured desktop runs")
def test_evidence():
    root = Path(__file__).resolve().parents[2] / "artifacts" / "p708"
    names = os.environ["P708_RUNS"].split(",")
    assert len(set(names)) == len(names) == 3
    for name, mode in zip(names, ["positive", "fault", "replay"], strict=True):
        run = root / name
        state = json.loads((run / "cleanup.json").read_text())
        assert state["mode"] == mode and state["server"] == 0
        assert not state["listeners"] and not state["container"]
        client = [
            json.loads(x) for x in (run / "client.jsonl").read_text().splitlines()
        ]
        server = [
            json.loads(x) for x in (run / "server.jsonl").read_text().splitlines()
        ]
        assert [x["code"] for x in server if x["event"] == "ws_close"] == [1000, 4001]
        assert any(x.get("closed") is True for x in server)
        assert any(x["event"] == "rejected" for x in server)
        assert any(x["event"] == "suppressed" and x["subscribers"] == 0 for x in server)
        assert server[-1]["event"] == "stopped"
        broker = (run / "broker.log").read_text()
        assert f"jtp/{name}/test" in broker
        assert broker.count("Received PUBLISH from " + name) == 2
        assert broker.count("Sending PUBLISH to " + name) == 1
        assert broker.count("Received DISCONNECT from " + name) == 2
        assert "Sending UNSUBACK" in broker
        assert client[-1]["event"] == ("FAIL" if mode == "fault" else "PASS")
        if mode == "fault":
            assert "299" in client[-1]["message"] and "298" in client[-1]["message"]
        assert (
            run / ("failure.png" if mode == "fault" else "pass.png")
        ).stat().st_size > 5000
