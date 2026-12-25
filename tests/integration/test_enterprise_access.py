"""Enterprise request, artifact, service and revocation boundaries."""

import asyncio
import json
from hashlib import sha256
from secrets import token_urlsafe

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.core.ids import new_id
from app.db import get_sessionmaker, utcnow
from app.main import create_app
from app.mcp.server import call_tool
from app.models import AuditLog, ExecutionAttachment, ExecutionRun
from app.workers import tasks

API = "/api/v1"
ENTERPRISE = f"{API}/enterprise"
pytestmark = pytest.mark.requires_db


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def digest(value):
    return sha256(value.encode()).hexdigest()


@pytest.fixture(name="enterprise")
def enterprise_fixture(database_ready, monkeypatch, unique):
    bootstrap = token_urlsafe(32)
    with monkeypatch.context() as settings:
        settings.setenv("JayTestPilot_ACCESS_MODE", "enterprise")
        settings.setenv("JayTestPilot_ENTERPRISE_BOOTSTRAP_SHA256", digest(bootstrap))
        get_settings.cache_clear()
        try:
            with TestClient(create_app()) as client:
                yield client, bearer(bootstrap), settings, unique
        finally:
            get_settings.cache_clear()


def ok(response, expected):
    assert response.status_code == expected, response.text
    return response.json() if response.content else None


def account(client, bootstrap, name, kind="human"):
    token = token_urlsafe(32)
    data = ok(client.post(f"{ENTERPRISE}/accounts", headers=bootstrap, json={
        "actor": name, "kind": kind, "token_sha256": digest(token),
    }), 201)
    assert "token_sha256" not in data
    return data, token


def member(client, caller, org, user, role="member"):
    ok(client.put(
        f"{ENTERPRISE}/organizations/{org}/members/{user}", headers=caller, json={"role": role},
    ), 200)


def project_members(org, project):
    return f"{ENTERPRISE}/organizations/{org}/projects/{project}/members"


def grant(client, caller, org, project, user, role):
    url = project_members(org, project)
    ok(client.put(f"{url}/{user}", headers=caller, json={"role": role}), 200)
    return f"{url}/{user}"


def setup_org(client, bootstrap, name, project_name):
    organization_id = ok(client.post(
        f"{ENTERPRISE}/organizations", headers=bootstrap, json={"name": name},
    ), 201)["id"]
    admin, token = account(client, bootstrap, name)
    headers = bearer(token)
    member(client, bootstrap, organization_id, admin["id"], "admin")
    projects = [
        ok(client.post(f"{API}/projects", headers=headers, json={
            "name": project_name + suffix, "organization_id": organization_id,
        }), 201)
        for suffix in ["-1", "-2"]
    ]
    assert all(row["organization_id"] == organization_id for row in projects)
    return organization_id, headers, [row["id"] for row in projects]


def test_organization_project_policy_attachment_and_session_revocation(enterprise, monkeypatch):
    client, bootstrap, _, unique = enterprise
    label = unique("tenant")
    org_a, admin_a, (a1, a2) = setup_org(client, bootstrap, label + "-a", label)
    org_b, admin_b, (b1, b2) = setup_org(client, bootstrap, label + "-b", label)
    overlap, token = account(client, bootstrap, label + "-overlap")
    headers = bearer(token)
    for org, admin in [(org_a, admin_a), (org_b, admin_b)]:
        member(client, admin, org, overlap["id"])
    revocation = grant(client, admin_a, org_a, a1, overlap["id"], "operator")
    grant(client, admin_b, org_b, b1, overlap["id"], "viewer")

    assert ok(client.get(f"{API}/projects?page_size=1", headers=headers), 200)["total"] == 2
    assert ok(client.get(f"{API}/projects", headers=admin_a), 200)["total"] == 2
    projects = ok(client.get(f"{API}/projects", headers=headers), 200)
    assert {row["id"] for row in projects["items"]} == {a1, b1}
    assert client.get(f"{API}/projects", headers=bootstrap).status_code == 401
    assert client.get(f"{API}/projects/{b1}", headers=admin_a).status_code == 403
    assert client.get(f"{API}/projects/{a2}", headers=headers).status_code == 403
    assert client.get(f"{API}/projects/{b2}", headers=headers).status_code == 403
    assert client.get(f"{API}/projects/{a1}?project_id={b1}", headers=headers).status_code == 403
    assert client.get(f"{ENTERPRISE}/organizations/{org_b}/members", headers=admin_a).status_code == 403
    assert client.post(f"{API}/projects", headers=admin_a, json={
        "name": label, "organization_id": org_b,
    }).status_code == 403
    assert client.post(f"{API}/projects", headers=admin_a, json={
        "name": label + "-1", "organization_id": org_a,
    }).status_code == 409

    for route in [
        "knowledge/sources", "skills/versions", "quality-trends", "model-calls",
        "tasks", "ci-builds", "test-runs/run_unknown/attachments/att_unknown/timeline",
    ]:
        result = client.get(f"{API}/{route}", params={"project_id": b2}, headers=headers)
        assert result.status_code == 403, (route, result.text)
    assert client.post(f"{API}/knowledge/search", headers=headers, json={
        "project_id": b2, "query": "synthetic",
    }).status_code == 403

    env = ok(client.post(f"{API}/projects/{a1}/environments", headers=admin_a, json={
        "name": "Synthetic", "base_url": "http://sut-a:8001",
    }), 201)
    monkeypatch.setattr(tasks, "dispatch", lambda *_args, **_kwargs: True)
    task_body = {"project_id": a1, "environment_id": env["id"], "task_type": "noop_probe"}
    task_headers = {**headers, "Idempotency-Key": unique("enterprise-task")}
    task = ok(client.post(f"{API}/tasks", headers=task_headers, json=task_body), 202)
    task_id = task["task_id"]
    assert ok(client.post(f"{API}/tasks", headers=task_headers, json=task_body), 200)["task_id"] == task_id
    assert client.post(f"{API}/tasks", headers=task_headers, json={
        **task_body, "project_id": b1,
    }).status_code == 403
    hidden_env = ok(client.post(f"{API}/projects/{b2}/environments", headers=admin_b, json={
        "name": "Synthetic", "base_url": "http://sut-a:8001",
    }), 201)
    hidden_task_headers = {**admin_b, "Idempotency-Key": unique("hidden-task")}
    ok(client.post(f"{API}/tasks", headers=hidden_task_headers, json={
        **task_body, "project_id": b2, "environment_id": hidden_env["id"],
    }), 202)
    visible = ok(client.get(f"{API}/tasks?page_size=1", headers=headers), 200)
    assert visible["total"] == 1 and [row["task_id"] for row in visible["items"]] == [task_id]
    assert client.get(f"{API}/tasks/{task_id}", headers=headers).status_code == 403
    assert client.get(f"{API}/tasks/{task_id}?project_id={b1}", headers=headers).status_code == 403
    assert client.post(
        f"{API}/tasks/{task_id}/approve?project_id={a1}", headers=headers, json={},
    ).status_code == 403

    run_id, attachment_id = new_id("run"), new_id("att")
    evidence = b"synthetic attachment"
    with get_sessionmaker()() as session:
        session.add(ExecutionRun(
            id=run_id, task_id=task_id, project_id=a1, attempt=1, status="FAILED", deadline_at=utcnow(),
        ))
        session.flush()
        session.add(ExecutionAttachment(
            id=attachment_id, run_id=run_id, kind="SCREENSHOT",
            data=evidence, sha256=sha256(evidence).hexdigest(),
        ))
        session.commit()
    path = f"{API}/test-runs/{run_id}/attachments/{attachment_id}"
    download = client.get(path, headers=headers, params={"project_id": a1})
    assert download.status_code == 200 and download.content == evidence
    assert download.headers["X-Content-SHA256"] == sha256(evidence).hexdigest()
    assert client.get(path, headers=admin_b, params={"project_id": a1}).status_code == 403
    assert client.get(path, headers=headers, params={"project_id": b1}).status_code in {403, 404}

    ok(client.post(f"{API}/access/session", headers={**headers, "Sec-Fetch-Site": "same-origin"}), 204)
    info = ok(client.get(f"{API}/access/session"), 200)
    assert info["project_roles"] == {a1: "operator", b1: "viewer"}
    ok(client.delete(revocation, headers=admin_a), 204)
    assert client.get(f"{API}/projects/{a1}").status_code == 403
    assert client.get(f"{API}/projects/{b1}").status_code == 200
    with get_sessionmaker()() as session:
        audit = session.scalar(select(AuditLog).where(
            AuditLog.action == "project.member.remove", AuditLog.resource_ref == overlap["id"],
        ))
        assert audit.project_id == a1 and audit.details["organization_id"] == org_a
        assert audit.actor == label + "-a" and audit.request_id


def test_mcp_ci_and_runner_use_independent_project_credentials(enterprise, monkeypatch):
    client, bootstrap, settings, unique = enterprise
    label = unique("service")
    org, admin, (p1, p2) = setup_org(client, bootstrap, label, label)
    services = {}
    for kind in ("mcp", "ci", "runner"):
        row, token = account(client, bootstrap, f"{label}-{kind}", kind)
        member(client, admin, org, row["id"])
        grant(client, admin, org, p1, row["id"], "operator")
        services[kind] = row, token
    mcp, mcp_token = services["mcp"]
    ci, ci_token = services["ci"]
    runner, runner_token = services["runner"]
    settings.setenv("JayTestPilot_MCP_TOKEN", mcp_token)
    settings.setenv("JayTestPilot_RUNNER_TOKEN", runner_token)
    settings.setenv("JayTestPilot_CI_SOURCES", json.dumps({
        label: {
            "project_id": p1, "platform": "github", "pipeline": "synthetic/ci",
            "host": "example.com", "account_id": ci["id"],
        }
    }))
    get_settings.cache_clear()

    def tool(name, **values):
        return json.loads(asyncio.run(call_tool(name, values))[0].text)

    assert tool("list_projects")["total"] == 1
    assert tool("get_project_context", project_id=p1)["project_id"] == p1
    assert tool("get_project_context", project_id=p2)["error"]["code"] == "PROJECT_SCOPE_MISMATCH"
    assert client.get(f"{API}/projects", headers=bearer(mcp_token)).status_code == 401

    ci_path = f"{API}/ci-sources/{label}/builds"
    data = {
        "project_id": p1, "platform": "github", "pipeline": "synthetic/ci", "status": "PENDING",
        "build": "1", "commit": "a" * 40, "build_url": "https://example.com/build/1",
    }
    for credential in (runner_token, mcp_token):
        assert client.post(ci_path, headers=bearer(credential), json=data).status_code == 401
    ok(client.post(ci_path, headers=bearer(ci_token), json=data), 200)
    assert client.post(ci_path, headers=bearer(ci_token), json={
        **data, "project_id": p2,
    }).status_code == 403

    monkeypatch.setattr(tasks, "dispatch", lambda *_args, **_kwargs: True)

    def create_task(project_id):
        env = ok(client.post(f"{API}/projects/{project_id}/environments", headers=admin, json={
            "name": unique("synthetic"), "base_url": "http://sut-a:8001",
        }), 201)
        return ok(client.post(f"{API}/tasks", headers={**admin, "Idempotency-Key": unique("runner")}, json={
            "project_id": project_id, "environment_id": env["id"], "task_type": "noop_probe",
        }), 202)["task_id"]

    allowed, denied = create_task(p1), create_task(p2)
    assert tasks.run_task.run(allowed)["status"] == "SUCCEEDED"
    assert tasks.run_task.run(denied)["status"] == "PROJECT_SCOPE_MISMATCH"
    queued = ok(client.get(f"{API}/tasks/{denied}?project_id={p2}", headers=admin), 200)
    assert queued["status"] == "QUEUED" and queued["attempt_count"] == 0

    replacement = token_urlsafe(32)
    ok(client.put(f"{ENTERPRISE}/accounts/{ci['id']}/credential", headers=bootstrap, json={
        "token_sha256": digest(replacement),
    }), 200)
    assert client.post(ci_path, headers=bearer(ci_token), json=data).status_code == 401
    ok(client.post(ci_path, headers=bearer(replacement), json=data), 200)
    for row in (mcp, runner):
        ok(client.patch(f"{ENTERPRISE}/accounts/{row['id']}", headers=bootstrap, json={
            "enabled": False,
        }), 200)
    assert tool("list_projects")["error"]["code"] == "AUTHENTICATION_REQUIRED"
    assert tasks.run_task.run(create_task(p1))["status"] == "PROJECT_SCOPE_MISMATCH"
