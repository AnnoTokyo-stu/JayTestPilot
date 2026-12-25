"""Role enforcement at the REST and MCP entry points and provider metadata probing."""

import asyncio
import json
from contextlib import contextmanager
from hashlib import sha256
from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient

from app import model_config
from app.core.config import get_settings
from app.main import create_app
from app.mcp.server import call_tool
from tests.conftest import sut_a_url
from tests.integration.test_project_scope import make_environment, make_project

API = "/api/v1"
pytestmark = pytest.mark.requires_db


@pytest.fixture
def secured(client, unique, monkeypatch):
    first = make_project(client, unique("access"))
    second = make_project(client, unique("other"))
    env = make_environment(client, first, "authorized", sut_a_url())
    other_env = make_environment(client, second, "different", sut_a_url())
    tokens = {role: token_urlsafe(32) for role in ("admin", "operator", "reviewer", "viewer")}
    grants = [
        {"actor": role, "role": role, "projects": [] if role == "admin" else [first],
         "sha256": sha256(token.encode()).hexdigest()}
        for role, token in tokens.items()
    ]
    secret = token_urlsafe(32)
    with monkeypatch.context() as config:
        config.setenv("JayTestPilot_ACCESS_MODE", "token")
        config.setenv("JayTestPilot_ACCESS_GRANTS", json.dumps(grants))
        config.setenv("JayTestPilot_MODEL_SECRETS", json.dumps({"JTP_MODEL_DEMO": secret}))
        config.setenv("JayTestPilot_MCP_TOKEN", tokens["viewer"])
        get_settings.cache_clear()
        try:
            with TestClient(create_app()) as authorized:
                yield authorized, first, second, env, other_env, tokens, secret
        finally:
            get_settings.cache_clear()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_rest_roles_scope_cookie_and_approval_identity(secured, unique, monkeypatch):
    client, project, other, environment, other_env, tokens, _ = secured
    admin = bearer(tokens["admin"])
    operator = bearer(tokens["operator"])
    reviewer = bearer(tokens["reviewer"])
    viewer = bearer(tokens["viewer"])
    assert client.get(f"{API}/projects").status_code == 401
    assert client.get(f"{API}/access/session").json()["authenticated"] is False
    assert client.get(f"{API}/projects", headers=admin).json()["total"] >= 2
    assert [p["id"] for p in client.get(f"{API}/projects", headers=viewer).json()["items"]] == [project]
    assert client.get(f"{API}/projects/{other}", headers=viewer).status_code == 403
    assert client.get(f"{API}/environments/{other_env['id']}", headers=viewer,
                      params={"project_id": project}).status_code == 403
    for scope, expected in ((project, 200), (other, 403)):
        response = client.get(f"{API}/agent/assets", headers=viewer, params={"project_id": scope})
        assert response.status_code == expected
    assert client.get(f"{API}/tasks", headers=viewer).status_code == 403
    for suffix in ("/evidence/example", "/attachments/example"):
        assert client.get(f"{API}/test-runs/example{suffix}", headers=viewer,
                          params={"project_id": other}).status_code == 403

    assert client.post(f"{API}/access/session", headers=viewer).status_code == 403
    login = client.post(f"{API}/access/session", headers={**viewer, "Sec-Fetch-Site": "same-origin"})
    assert login.status_code == 204
    assert "httponly" in login.headers["set-cookie"].lower()
    assert client.get(f"{API}/projects").status_code == 200
    assert client.get(f"{API}/projects", headers=bearer(token_urlsafe(32))).status_code == 401
    assert client.delete(f"{API}/access/session", headers={"Sec-Fetch-Site": "same-site"}).status_code == 403
    assert client.delete(f"{API}/access/session", headers={"Sec-Fetch-Site": "same-origin"}).status_code == 204
    assert client.get(f"{API}/projects").status_code == 401

    payload = {"name": unique("fixture"), "values": {"amount": 3}, "project_id": project}
    assert client.post(f"{API}/shared-fixtures", json=payload, headers=viewer).status_code == 403
    conflict = client.post(
        f"{API}/shared-fixtures", content=json.dumps({**payload, "project_id": other}),
        params={"project_id": project}, headers={**operator, "Content-Type": "application/problem+json"},
    )
    assert conflict.status_code == 403
    created = client.post(f"{API}/shared-fixtures", json=payload, headers=operator)
    assert created.status_code == 201, created.text
    fixture = created.json()
    review = f"{API}/shared-fixtures/{fixture['id']}/review"
    decision = {"decision": "APPROVE", "digest": fixture["digest"]}
    assert client.post(review, params={"project_id": project}, json=decision, headers=operator).status_code == 403
    approved = client.post(review, params={"project_id": project}, json=decision, headers=reviewer)
    assert approved.status_code == 200
    assert approved.json()["reviewed_by"] == "reviewer"
    run_body = {"project_id": project, "preflight_id": "not-present", "digest": "0" * 64}
    assert client.post(f"{API}/test-runs", headers={**viewer, "Idempotency-Key": unique("read-only")},
                       json=run_body).status_code == 403
    assert client.post(f"{API}/test-runs", headers={**operator, "Idempotency-Key": unique("execute")},
                       json=run_body).status_code == 404

    monkeypatch.setattr("app.workers.tasks.dispatch", lambda task: None)
    task = client.post(
        f"{API}/tasks", headers={**operator, "Idempotency-Key": unique("new-task")},
        json={"project_id": project, "environment_id": environment["id"],
              "task_type": "api_business_flow_run", "payload": {}},
    )
    assert task.status_code == 202, task.text
    result = client.post(
        f"{API}/tasks/{task.json()['task_id']}/approve", params={"project_id": project},
        headers=reviewer, json={"approver": "untrusted-label", "approved_execution_version": "demo-v1"},
    )
    assert result.status_code == 200, result.text
    assert result.json()["approval"]["approver"] == "reviewer"


def test_mcp_enforces_project_grants_and_read_only_role(secured, monkeypatch):
    _, project, other, _, _, tokens, _ = secured

    def call(name, **arguments):
        result = asyncio.run(call_tool(name, arguments))
        return json.loads(result[0].text)

    assert [p["project_id"] for p in call("list_projects")["projects"]] == [project]
    assert call("get_project_context", project_id=project)["project_id"] == project
    assert call("get_project_context", project_id=other)["error"]["code"] == "PROJECT_SCOPE_MISMATCH"
    assert call("get_task_status", task_id="example")["error"]["code"] == "PROJECT_SCOPE_MISMATCH"
    assert call("start_plan_run", project_id=project)["error"]["code"] == "PERMISSION_DENIED"
    monkeypatch.setenv("JayTestPilot_MCP_TOKEN", token_urlsafe(32))
    get_settings.cache_clear()
    assert call("list_projects")["error"]["code"] == "AUTHENTICATION_REQUIRED"
    monkeypatch.setenv("JayTestPilot_MCP_TOKEN", tokens["reviewer"])
    get_settings.cache_clear()
    assert call("list_projects")["total"] == 1
    from app.mcp.tools import TOOLS

    monkeypatch.setitem(TOOLS, "list_projects", lambda: {
        "title": "password=blocked", "nested": ({"密码": "blocked", "token": "blocked"},),
        "metadata": object(), "total": 1,
    })
    projected = call("list_projects")
    assert projected["total"] == 1 and "blocked" not in json.dumps(projected)
    assert projected["metadata"] == "[object]"


def test_model_config_stores_refs_and_probes_only_fixed_provider(secured, monkeypatch):
    client, project, other, _, _, tokens, secret = secured
    url = f"{API}/model-config/{project}"
    headers = bearer(tokens["admin"])
    config = {"provider": "deepseek", "model": "synthetic-model", "secret_ref": "env:JTP_MODEL_DEMO"}
    assert client.get(url, headers=bearer(tokens["viewer"])).status_code == 403
    assert client.get(url, headers=headers).json() == {"configuration": None}
    assert client.put(url, json={**config, "secret_ref": secret}, headers=headers).status_code == 400
    assert client.put(url, json={**config, "base_url": "https://example.invalid"}, headers=headers).status_code == 400
    saved = client.put(url, json=config, headers=headers)
    assert saved.status_code == 200, saved.text
    assert saved.json()["credential_available"] is True
    assert saved.json()["revision"] == 1
    assert secret not in saved.text
    assert client.get(f"{API}/model-config/{other}", headers=headers).json()["configuration"] is None

    class Reply:
        status_code = 200
        content = b'{"data":[{"id":"synthetic-model"}]}'

        def iter_content(self, size):
            return iter((self.content,))

    reply = Reply()

    @contextmanager
    def fake_get(session, url, **options):
        assert not session.trust_env
        assert url == "https://api.deepseek.com/models"
        assert options["allow_redirects"] is False
        assert options["headers"] == bearer(secret)
        yield reply

    monkeypatch.setattr(model_config.requests.Session, "get", fake_get)
    assert client.post(url + "/probe", headers=headers).json()["status"] == "AVAILABLE"
    reply.status_code = 302
    assert client.post(url + "/probe", headers=headers).json()["status"] == "PROVIDER_UNAVAILABLE"
    reply.status_code = 401
    rejected = client.post(url + "/probe", headers=headers)
    assert rejected.json()["status"] == "CREDENTIAL_REJECTED"
    assert secret not in rejected.text
    reply.status_code = 200
    reply.content = b"[]"
    assert client.post(url + "/probe", headers=headers).json()["status"] == "INVALID_PROVIDER_RESPONSE"
    reply.content = b'{"data":[]}'
    assert client.post(url + "/probe", headers=headers).json()["status"] == "MODEL_NOT_AVAILABLE"
    missing = client.put(url, json={**config, "secret_ref": "env:JTP_MODEL_UNUSED"}, headers=headers)
    assert missing.json()["revision"] == 2
    assert client.post(url + "/probe", headers=headers).json()["status"] == "SECRET_UNAVAILABLE"


def test_review_batch_roles(secured):
    client, project, other, _, _, tokens, _ = secured
    path = f"{API}/case-batches/review"
    payload = {"items": [{"version_id": "casev_missing", "decision": "APPROVED"}]}
    for role in ("operator", "viewer"):
        response = client.post(path, params={"project_id": project}, headers=bearer(tokens[role]), json=payload)
        assert response.status_code == 403
    headers = bearer(tokens["reviewer"])
    assert client.post(path, params={"project_id": other}, headers=headers, json=payload).status_code == 403
    response = client.post(path, params={"project_id": project}, headers=headers, json=payload)
    assert response.status_code == 200
    assert response.json()["results"][0]["code"] == "NOT_FOUND"
