import asyncio
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from integration import jobs, public_evidence
from integration.api import app
from integration.contracts import Approval
from integration.server import call_tool, rest_result

TASK_ID = "0" * 32


def test_rest_execution_requires_operator_approval_and_is_idempotent(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(jobs, "DATA", tmp_path)
    script = Path(tmp_path) / "test_generated_login.py"
    script.write_text("# approved version\n", encoding="utf-8")
    sha = hashlib.sha256(script.read_bytes()).hexdigest()
    with jobs.database() as connection:
        connection.execute(
            "INSERT INTO jobs (task_id, sha256, script, checkpoint, status) VALUES (?, ?, ?, ?, ?)",
            (TASK_ID, sha, str(script), "unused.sqlite", "awaiting_approval"),
        )
    client = TestClient(app)
    assert client.post("/v1/runs", json={"task_id": TASK_ID}).status_code == 409
    jobs.grant(Approval(task_id=TASK_ID, sha256=sha))
    first = client.post("/v1/runs", json={"task_id": TASK_ID, "timeout_seconds": 60})
    duplicate = client.post("/v1/runs", json={"task_id": TASK_ID, "timeout_seconds": 20})
    assert first.status_code == duplicate.status_code == 202
    assert first.json() == duplicate.json()
    assert first.json()["status"] == "queued"
    assert first.json()["timeout_seconds"] == 60
    assert client.post(f"/v1/runs/{TASK_ID}/cancel").json()["status"] == "cancelled"
    assert client.get(f"/v1/runs/{TASK_ID}/result").json()["status"] == "cancelled"


def test_rest_rejects_extra_inputs_and_unknown_targets() -> None:
    client = TestClient(app)
    assert client.post("/v1/runs", json={"task_id": TASK_ID, "approved": True}).status_code == 422
    assert client.get("/v1/snapshot?project_id=jaytestpilot&url=https://example.test").status_code == 422
    assert client.get("/v1/locators?project_id=jaytestpilot&target=unknown").status_code == 422
    assert client.get("/v1/runs/not-a-task").status_code == 422


def test_model_snapshot_exposes_only_reviewed_controls(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(jobs, "BENCHMARK", tmp_path)
    path = tmp_path / "snapshot" / "1_login.json"
    path.parent.mkdir()
    fixture_text = "synthetic-outside-projection"
    elements = []
    for index, (dom_id, tag, role, name, label) in enumerate(public_evidence.CONTROLS.values()):
        elements.append({
            "element_id": f"el_{index}", "tag": tag, "role": role, "accessible_name": name,
            "text": fixture_text, "label": label, "placeholder": "", "testid": "",
            "visible": True, "enabled": True, "attributes": {"id": dom_id}, "ancestors": [],
            "nearest_parent_id": "", "dom_path": fixture_text,
        })
    payload = {
        "run_id": tmp_path.name, "page_id": "1_login", "captured_at": "2026-12-07T00:00:00Z",
        "url": "http://127.0.0.1:3000/#/login", "title": "OWASP Juice Shop", "elements": elements,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")
    client = TestClient(app)
    response = client.get("/v1/snapshot?project_id=jaytestpilot")
    assert response.status_code == 200
    assert len(response.json()["elements"]) == 3
    assert fixture_text not in response.text

    elements[0]["accessible_name"] = fixture_text
    path.write_text(json.dumps(payload), encoding="utf-8")
    response = client.get("/v1/snapshot?project_id=jaytestpilot")
    assert response.status_code == 503 and fixture_text not in response.text


def test_mcp_backend_error_bodies_are_not_forwarded() -> None:
    body = {"detail": "synthetic-backend-diagnostic"}
    result = rest_result(httpx.Response(503, json=body))
    assert result.isError
    assert result.structuredContent is None
    assert "synthetic-backend-diagnostic" not in result.content[0].text


def test_mcp_invalid_tool_arguments_are_not_echoed() -> None:
    with ThreadPoolExecutor(max_workers=1) as executor:
        request = call_tool("inspect_page", {"project_id": "synthetic-invalid-value"})
        result = executor.submit(asyncio.run, request).result()
    assert result.isError
    assert result.content[0].text == "Input rejected by the project schema"
