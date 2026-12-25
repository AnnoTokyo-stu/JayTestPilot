import hashlib
import json
import secrets
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app import services
from app.api.defects import match_basis
from app.core.config import get_settings
from app.db import get_sessionmaker, utcnow
from app.main import app
from app.models import AgentTask, Environment, EnvironmentSnapshot, ExecutionRun, ExecutionStep


def failed_run(project, name):
    with get_sessionmaker()() as session:
        env = Environment(id=services.new_id("env"), project_id=project, name=name,
                          base_url="http://sut-a:8001")
        session.add(env)
        session.flush()
        snapshot = EnvironmentSnapshot(
            id=services.new_id("snap"), project_id=project, environment_id=env.id,
            environment_version=1, base_url=env.base_url, created_at=utcnow(),
        )
        session.add(snapshot)
        session.flush()
        task = AgentTask(
            id=services.new_id("task"), project_id=project, environment_id=env.id,
            environment_snapshot_id=snapshot.id, task_type="TEST", status="FAILED",
            idempotency_key=name, request_fingerprint="test", payload={"digest": "test"},
        )
        session.add(task)
        session.flush()
        run = ExecutionRun(
            id=services.new_id("run"), project_id=project, task_id=task.id, attempt=1,
            status="FAILED", deadline_at=utcnow(), reason_code="HTTP_ASSERTION_FAILED",
        )
        session.add(run)
        session.flush()
        session.add(ExecutionStep(
            id=services.new_id("step"), run_id=run.id, ordinal=1,
            summary={"key": "cart", "status": "FAILED", "expected_status": 200},
        ))
        session.commit()
        return run.id


def test_defect_workflow_scope_and_reviewer(client, unique, monkeypatch):
    first, other = [client.post("/api/v1/projects", json={"name": unique("defects")})
                    .json()["id"] for _ in range(2)]
    run1, run2, foreign = [failed_run(project, unique("env")) for project in (first, first, other)]
    path = "/api/v1/defects"
    data = {"project_id": first, "run_id": run1, "title": "购物车刷新失败"}

    def submit(_index):
        with TestClient(app) as api:
            return api.post(path, json=data).json()

    with ThreadPoolExecutor(max_workers=3) as executor:
        responses = list(executor.map(submit, range(3)))
    assert len({row["id"] for row in responses}) == 1
    first_id = responses[0]["id"]
    second_id = client.post(path, json={**data, "run_id": run2}).json()["id"]
    foreign_id = client.post(path, json={**data, "project_id": other, "run_id": foreign}).json()["id"]
    url = path + "/" + first_id
    matches = client.get(url + "/similar", params={"project_id": first}).json()["items"]
    assert [item["id"] for item in matches] == [second_id]
    assert client.get(url + "/similar", params={"project_id": other}).status_code == 403
    assert client.post(path, json={**data, "run_id": foreign}).status_code == 403

    settings = get_settings()
    grants = []
    headers = {}
    for role in ("admin", "operator", "reviewer"):
        token = secrets.token_urlsafe(32)
        headers[role] = {"Authorization": f"Bearer {token}"}
        grants.append({"actor": role, "role": role, "projects": [first],
                       "sha256": hashlib.sha256(token.encode()).hexdigest()})
    monkeypatch.setattr(settings, "access_mode", "token")
    monkeypatch.setattr(settings, "access_grants", SecretStr(json.dumps(grants)))
    monkeypatch.setattr(settings, "defect_issue_hosts", "issues.example.test")
    verdict = {"project_id": first, "decision": "CONFIRMED", "note": "原运行证据已复核"}
    assert client.post(url + "/review", json=verdict, headers=headers["operator"]).status_code == 403
    assert client.post(url + "/review", json=verdict, headers=headers["reviewer"]).status_code == 200
    draft = client.get(url + "/draft", params={"project_id": first}, headers=headers["reviewer"])
    assert draft.status_code == 200 and draft.json()["run_id"] == run1
    assert draft.headers["content-disposition"].endswith('.json"')
    issue = {"project_id": first, "url": "https://issues.example.test/issues/1"}
    linked = client.put(url + "/issue", json=issue, headers=headers["reviewer"])
    assert linked.status_code == 200 and linked.json()["issue_url"] == issue["url"]
    unlinked = client.put(url + "/issue", json={**issue, "url": None}, headers=headers["reviewer"])
    assert unlinked.status_code == 200 and unlinked.json()["issue_url"] is None
    other_url = path + "/" + second_id + "/review"
    duplicate = {**verdict, "decision": "DUPLICATE", "duplicate_of": foreign_id}
    assert client.post(other_url, json=duplicate, headers=headers["reviewer"]).status_code == 403
    linked_duplicate = client.post(other_url, json={**duplicate, "duplicate_of": first_id},
                                   headers=headers["reviewer"])
    assert linked_duplicate.status_code == 200 and linked_duplicate.json()["duplicate_of"] == first_id


def test_fixed_duplicate_ranking():
    domains = (
        "cart-total", "login-rate", "invoice-tax", "session-expiry", "shipment-zone", "search-filter",
        "product-stock", "discount-stacking", "email-template", "refund-state", "currency", "checkout",
    )
    positives = {
        name: ({"step": name, "asset": name, "reason": "ASSERTION_FAILED"}, f"{name} calculation")
        for name in domains
    }
    negatives = {f"other-{index}": ({"step": f"aux-{index}", "reason": "ASSERTION_FAILED"},
                                    f"unrelated screen {index}") for index in range(8)}
    correct = 0
    for label, (reference, title) in positives.items():
        query = {**reference, "reason": "UI_ASSERTION_FAILED"}
        scored = [(match_basis(query, data, title + " differs", heading)[0], key)
                  for key, (data, heading) in (positives | negatives).items()]
        top = [key for score, key in sorted(scored, reverse=True)[:3] if score >= 6]
        assert not any(key in negatives for key in top)
        correct += label in top
    assert correct / len(domains) >= 0.8
