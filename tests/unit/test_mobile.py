"""Synthetic W3C responses only, no device required."""

import json
from unittest.mock import Mock

import pytest
from pilots import mobile


@pytest.mark.parametrize("platform", ["IOS", "ANDROID"])
def test_replay_and_quarantine(monkeypatch, tmp_path, platform):
    pool = tmp_path / "slots.json"
    pool.write_text(json.dumps([{"serial": "sim-1", "platform": platform, "port": 4723}]))
    config = {"JTP_DEVICE_POOL": str(pool)}
    scenario = {"kind": platform, "timeout_seconds": 20, "appium": {"recording": ["INCREMENTED"] * 2}}
    events = []
    device = Mock()
    device.present.return_value = False
    device.cleanup.return_value = True
    monkeypatch.setattr(mobile, "prepare", lambda *_: device)

    class Client:
        def call(self, action, body=None):
            if action == "lease":
                return {"state": "RUNNING", "cancel_requested": mode == "cancel" and "click" in events}
            assert action == "complete"
            return body

    def send(self, path, timeout, data=None, method=None):
        if method == "DELETE":
            events.append("delete")
        elif not path:
            caps = data["capabilities"]["alwaysMatch"]
            assert caps["appium:automationName"] == ("XCUITest" if platform == "IOS" else "UiAutomator2")
            with pytest.raises(mobile.DriverError):
                mobile.reserve(pool, platform)
            return {"sessionId": "session-1"}
        if mode == "lost":
            raise ConnectionError
        if path == "/source":
            return f'<node label="Count: {events.count("click")}"/>'
        if path == "/element":
            return {mobile.ELEMENT: "button"}
        if path.endswith("/click"):
            events.append("click")
        if path.endswith("/screenshot"):
            return "iVBORw0KGgo="

    monkeypatch.setattr(mobile.Session, "send", send)
    for mode in ("cancel", "success", "lost"):
        events.clear()
        result = mobile.replay(Client(), {"scenario": scenario}, config)
        assert events[-1] == "delete"
        if mode == "cancel":
            assert result["outcome"] == "CANCELLED" and events.count("click") == 1
        if mode == "success":
            assert result["observed_count"] == 2 and result["screenshot_b64"]
        if mode == "lost":
            assert result["outcome"] == "DRIVER_ERROR" and result["cleanup"] == "UNCONFIRMED"
            with pytest.raises(mobile.DriverError):
                mobile.reserve(pool, platform)
        else:
            assert result["cleanup"] == "VERIFIED"
    assert device.cleanup.call_count == 3
