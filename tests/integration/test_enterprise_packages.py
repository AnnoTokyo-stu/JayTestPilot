"""Enterprise pilot acceptance with a real loopback HTTP provider and PostgreSQL."""

import base64
import json
import socket
from datetime import timedelta
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import get_settings
from app.core.ids import new_id
from app.db import get_sessionmaker, utcnow
from app.models import AgentTask, ExecutionRun, RunnerNode
from app.workers import api_jobs, nodes, tasks
from tests.integration.test_enterprise_access import (
    API,
    ENTERPRISE,
    account,
    bearer,
    enterprise_fixture,  # noqa: F401
    grant,
    member,
    ok,
    setup_org,
)

pytestmark = pytest.mark.requires_db


@pytest.fixture
def provider():
    state = {}

    class Handler(BaseHTTPRequestHandler):
        def respond(self):
            size = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(size) if size else b""
            status, result = state["reply"](self.command, self.path, self.headers, body)
            data = result if isinstance(result, bytes) else json.dumps(result).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except BrokenPipeError:
                pass  # Timed-out loopback client.

        do_GET = respond
        do_POST = respond
        do_PUT = respond

        def log_message(self, *_args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def make_task(client, admin, project, label, monkeypatch):
    monkeypatch.setattr(tasks, "dispatch", lambda *_args, **_kwargs: True)
    env = ok(client.post(f"{API}/projects/{project}/environments", headers=admin, json={
        "name": label, "base_url": "http://sut-a:8001",
    }), 201)
    return ok(client.post(f"{API}/tasks", headers={**admin, "Idempotency-Key": label}, json={
        "project_id": project, "environment_id": env["id"], "task_type": "noop_probe",
    }), 202)["task_id"]


def test_oidc_nonce_callback_revoke_and_audit(enterprise, provider):
    client, bootstrap, settings, unique = enterprise
    base, upstream = provider
    label = unique("oidc")
    org, admin, (project, _) = setup_org(client, bootstrap, label, label)
    user, _ = account(client, bootstrap, label + "-user")
    member(client, admin, org, user["id"])
    access = grant(client, admin, org, project, user["id"], "viewer")
    other, second_admin, (second, hidden) = setup_org(client, bootstrap, label + "-b", label)
    member(client, second_admin, other, user["id"])
    grant(client, second_admin, other, second, user["id"], "viewer")
    settings.setenv("JayTestPilot_OIDC_ISSUER", base)
    settings.setenv("JayTestPilot_OIDC_CLIENT_ID", "acceptance")
    settings.setenv("JayTestPilot_OIDC_REDIRECT_URI", f"http://127.0.0.1{API}/access/oidc/callback")
    get_settings.cache_clear()
    ok(client.put(f"{ENTERPRISE}/accounts/{user['id']}/oidc", headers=bootstrap, json={
        "subject": "fixture-subject",
    }), 200)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk["kid"] = "fixture-key"

    def reply(method, path, _headers, body):
        if path == "/.well-known/openid-configuration":
            return 200, {"issuer": base, "authorization_endpoint": base + "/authorize",
                         "token_endpoint": base + "/token", "jwks_uri": base + "/keys"}
        if path == "/keys":
            return 200, {"keys": [jwk]}
        assert path == "/token" and method == "POST"
        values = parse_qs(body.decode())
        verifier = values["code_verifier"][0]
        computed = base64.urlsafe_b64encode(sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        assert computed == upstream["challenge"]
        token = jwt.encode({
            "iss": base, "aud": "acceptance", "sub": "fixture-subject",
            "iat": utcnow(), "exp": utcnow() + timedelta(minutes=5), "nonce": upstream["nonce"],
        }, key, algorithm="RS256", headers={"kid": "fixture-key"})
        return 200, {"id_token": token}

    upstream["reply"] = reply
    start = client.get(f"{API}/access/oidc/start", follow_redirects=False)
    assert start.status_code == 303
    query = parse_qs(urlsplit(start.headers["location"]).query)
    assert query["code_challenge_method"] == ["S256"]
    upstream["nonce"], upstream["challenge"] = query["nonce"][0], query["code_challenge"][0]
    response = client.get(f"{API}/access/oidc/callback", follow_redirects=False,
                          params={"state": query["state"][0], "code": "fixture-code"})
    assert response.status_code == 303
    assert client.get(f"{API}/projects/{project}").status_code == 200
    assert client.get(f"{API}/access/oidc/callback", follow_redirects=False,
                      params={"state": query["state"][0], "code": "fixture-code"}).status_code == 401
    assert client.post(f"{API}/tasks", headers={"Sec-Fetch-Site": "same-origin", "X-Request-Id": "denied-fixture"},
                       json={"project_id": project}).status_code == 403
    audit_path = f"{ENTERPRISE}/organizations/{org}/audit"
    assert client.get(audit_path).status_code == 403
    records = ok(client.get(audit_path, headers=admin, params={"request_id": "denied-fixture"}), 200)["items"]
    assert len(records) == 1 and records[0]["actor"] == user["actor"]
    assert records[0]["action"] == "access.denied"
    export = client.get(audit_path, headers=admin, params={"export": "true", "project_id": project})
    assert export.status_code == 200 and export.headers["Content-Type"].startswith("application/x-ndjson")
    rows = [json.loads(line) for line in export.text.splitlines()]
    assert [row["id"] for row in rows if row["request_id"] == "denied-fixture"] == [records[0]["id"]]
    assert all(row["project_id"] == project and row["organization_id"] == org for row in rows)
    assert client.get(audit_path, headers=second_admin, params={"export": "true"}).status_code == 403
    exports = ok(client.get(audit_path, headers=admin, params={"action": "audit.export"}), 200)
    assert len(exports["items"]) == 1

    # A project revocation must not end an unrelated membership in the same SSO session.
    assert client.get(f"{API}/projects/{second}").status_code == 200
    assert client.get(f"{API}/projects/{hidden}").status_code == 403
    ok(client.delete(access, headers=admin), 204)
    assert client.get(f"{API}/projects/{project}").status_code == 403
    assert client.get(f"{API}/projects/{second}").status_code == 200
    ok(client.patch(f"{ENTERPRISE}/accounts/{user['id']}", headers=bootstrap, json={"enabled": False}), 200)
    assert not ok(client.get(f"{API}/access/session"), 200)["authenticated"]


def test_named_runners_keep_physical_ownership_and_limit(enterprise, monkeypatch):
    client, bootstrap, settings, unique = enterprise
    label = unique("runner")
    org, admin, (project, _) = setup_org(client, bootstrap, label, label)
    resources = {}
    for name in ("one", "two"):
        row, token = account(client, bootstrap, label + "-" + name, "runner")
        member(client, admin, org, row["id"])
        grant(client, admin, org, project, row["id"], "operator")
        resources[name] = row, token
        settings.setenv("JayTestPilot_RUNNER_NODE_ID", label + "-" + name)
        settings.setenv("JayTestPilot_RUNNER_TOKEN", token)
        get_settings.cache_clear()
        nodes.heartbeat()
    task_id = make_task(client, admin, project, unique("task"), monkeypatch)
    run_id = new_id("run")
    first, second = label + "-one", label + "-two"
    with get_sessionmaker()() as session:
        row = session.get(AgentTask, task_id)
        assert nodes.delivery_queue(row) == nodes.queue(first)
        row.status = "RUNNING"
        session.add(ExecutionRun(
            id=run_id, task_id=task_id, project_id=project, attempt=1, status="RUNNING",
            deadline_at=utcnow()+timedelta(seconds=60), runner_node_id=first,
            launch_attempted=True, side_effects="UNKNOWN",
        ))
        settings.setenv("JayTestPilot_RUNNER_PROJECT_LIMIT", "1")
        get_settings.cache_clear()
        session.commit()
        assert not nodes.can_start(session, row, second)
        session.get(RunnerNode, first).last_seen = utcnow()-timedelta(seconds=30)
        session.commit()
        assert nodes.delivery_queue(row) == nodes.queue(second)
    result = api_jobs.execute(task_id)
    assert result["reason_code"] == "RUNNER_LOST_RECONCILIATION_REQUIRED"
    with get_sessionmaker()() as session:
        run = session.get(ExecutionRun, run_id)
        assert (run.status, run.side_effects, run.cleanup_status) == ("FAILED", "UNKNOWN", "ERROR")
    ok(client.put(f"{ENTERPRISE}/runner-nodes/{second}", headers=bootstrap, json={"draining": True}), 200)
    status = ok(client.get(f"{ENTERPRISE}/organizations/{org}/runner-status",
                           headers=admin, params={"project_id": project}), 200)
    assert status["task_states"]["FAILED"] == 1 and status["nodes"][1]["draining"]


def test_model_fallback_vault_rotation_and_quota(enterprise, provider, monkeypatch):
    client, bootstrap, settings, unique = enterprise
    base, upstream = provider
    label = unique("models")
    _, admin, (project, _) = setup_org(client, bootstrap, label, label)
    task = make_task(client, admin, project, unique("model-task"), monkeypatch)
    upstream.update(calls=[], secret="fixture-key-one")

    def reply(method, path, headers, raw):
        if path == "/v1/fixture/data/project":
            assert headers["X-Vault-Token"] == upstream["vault"]
            return 200, {"data": {"data": {"key": upstream["secret"]}}}
        upstream["calls"].append(path)
        if path == "/gateway/chat/completions":
            return 503, {}
        assert method == "POST" and headers["Authorization"] == "Bearer " + upstream["secret"]
        assert json.loads(raw)["model"] == "fixture-local"
        return 200, {"choices": [{"message": {"content": "synthetic answer"}}],
                     "usage": {"prompt_tokens": 6, "completion_tokens": 3}}

    upstream["reply"], upstream["vault"] = reply, unique("vault")
    settings.setenv("JayTestPilot_VAULT_URL", base)
    settings.setenv("JayTestPilot_VAULT_TOKEN", upstream["vault"])
    settings.setenv("JayTestPilot_MODEL_ROUTES", json.dumps({project: {
        "primary": {"kind": "gateway", "base_url": base+"/gateway", "model": "fixture-gateway"},
        "fallback": {"kind": "local", "base_url": base+"/local", "model": "fixture-local",
                     "credential_ref": "vault:fixture/project#key"},
        "daily_requests": 2,
    }}))
    get_settings.cache_clear()
    data = {"task_id": task, "project_id": project, "text": "synthetic text",
            "data_level": "L0", "confirm_model_call": True}

    def call(key):
        return client.post(f"{API}/model-executions", headers={**admin, "Idempotency-Key": key}, json=data)

    first_key = unique("model")
    first = ok(call(first_key), 200)
    assert first["status"] == "SUCCEEDED" and first["provider"] == "local" and first["usage_id"]
    assert [item["status"] for item in first["attempts"]] == ["FAILED", "SUCCEEDED"]
    assert ok(call(first_key), 200)["replay"]
    assert len(upstream["calls"]) == 2
    upstream["secret"] = "fixture-key-rotated"
    assert ok(call(unique("model")), 200)["status"] == "SUCCEEDED"
    assert call(unique("model")).status_code == 409
    assert len(upstream["calls"]) == 4


def test_retired_vault_reference_stops_model_calls(enterprise, provider, monkeypatch):
    client, bootstrap, settings, unique = enterprise
    base, upstream = provider
    label = unique("rotation")
    org, admin, (project, _) = setup_org(client, bootstrap, label, label)
    task = make_task(client, admin, project, unique("rotation-task"), monkeypatch)
    vault_token, old, new = unique("vault"), unique("old"), unique("new")
    settings.setenv("JayTestPilot_VAULT_URL", base)
    settings.setenv("JayTestPilot_VAULT_TOKEN", vault_token)
    active = {"first": old}
    reads, calls = [], []

    def reply(method, path, headers, _body):
        if method == "GET" and path.startswith("/v1/fixture/data/"):
            name = path.rsplit("/", 1)[1]
            reads.append(name)
            if headers.get("X-Vault-Token") != vault_token:
                return 403, {}
            if name not in active:
                return 404, {}
            return 200, {"data": {"data": {"key": active[name]}}}
        calls.append(path)
        if method != "POST" or headers.get("Authorization") != "Bearer " + next(iter(active.values())):
            return 403, {}
        return 200, {"choices": [{"message": {"content": "synthetic"}}],
                     "usage": {"prompt_tokens": 6, "completion_tokens": 3}}

    upstream["reply"] = reply

    def route(name):
        settings.setenv("JayTestPilot_MODEL_ROUTES", json.dumps({project: {
            "primary": {"kind": "local", "base_url": base, "model": "fixture-local",
                        "credential_ref": f"vault:fixture/{name}#key"},
            "daily_requests": 3,
        }}))
        get_settings.cache_clear()

    def invoke():
        response = client.post(f"{API}/model-executions", headers={
            **admin, "Idempotency-Key": unique("invoke"),
        }, json={"project_id": project, "task_id": task, "text": "synthetic",
                 "data_level": "L0", "confirm_model_call": True})
        assert all(value not in response.text for value in (vault_token, old, new))
        return ok(response, 200)

    route("first")
    assert invoke()["status"] == "SUCCEEDED"
    active = {"second": new}
    failed = invoke()
    assert failed["status"] == "FAILED" and failed["answer"] is None
    assert "usage_id" not in failed and calls == ["/chat/completions"]
    route("second")
    assert invoke()["status"] == "SUCCEEDED"
    assert reads == ["first", "first", "second"] and calls == ["/chat/completions"] * 2
    export = client.get(f"{ENTERPRISE}/organizations/{org}/audit", headers=admin, params={
        "project_id": project, "action": "model.invoke", "export": "true",
    })
    assert export.status_code == 200 and len(export.text.splitlines()) == 3
    assert all(value not in export.text for value in (vault_token, old, new))


def test_confirmed_defect_workflow_and_ci_replay(enterprise, provider, monkeypatch):
    client, bootstrap, settings, unique = enterprise
    base, upstream = provider
    label = unique("defect")
    org, admin, (project, other) = setup_org(client, bootstrap, label, label)
    user, _ = account(client, bootstrap, label+"-owner")
    member(client, admin, org, user["id"])
    grant(client, admin, org, project, user["id"], "operator")
    task = make_task(client, admin, project, unique("defect-task"), monkeypatch)
    failed, passed = new_id("run"), new_id("run")
    with get_sessionmaker()() as session:
        session.get(AgentTask, task).payload = {"digest": "synthetic-approval"}
        for run, status, attempt in [(failed, "FAILED", 1), (passed, "SUCCEEDED", 2)]:
            session.add(ExecutionRun(id=run, task_id=task, project_id=project, attempt=attempt,
                                     status=status, deadline_at=utcnow()))
        session.commit()
    row = ok(client.post(f"{API}/defects", headers=admin, json={
        "title": "Synthetic defect", "run_id": failed, "project_id": project,
    }), 200)
    path = f"{API}/defects/{row['id']}"
    ok(client.post(path+"/review", headers=admin, json={"project_id": project, "decision": "CONFIRMED", "note": "Fixture"}), 200)
    upstream.update(count=0, attempts=0, version=1, token=unique("connector"))

    def reply(method, url, headers, payload):
        assert url == "/issues/" + row["id"] and headers["Idempotency-Key"] == row["id"]
        assert headers["Authorization"] == "Bearer " + upstream["token"]
        if method == "PUT":
            assert json.loads(payload) == {"title": "Synthetic defect"}
            upstream["attempts"] += 1
            if upstream["count"] == 0:
                upstream["count"] = 1
                return 503, {}  # External creation succeeded but its first response was lost.
        return 200, {"id": "ISSUE-1", "url": "https://issues.example.com/issue/1",
                     "version": upstream["version"], "status": "OPEN" if upstream["version"] == 1 else "CLOSED"}

    upstream["reply"] = reply
    settings.setenv("JayTestPilot_DEFECT_CONNECTORS", json.dumps({
        project: {"base_url": base, "token": upstream["token"], "issue_host": "issues.example.com"},
    }))
    ci, ci_token = account(client, bootstrap, label+"-ci", "ci")
    member(client, admin, org, ci["id"])
    grant(client, admin, org, project, ci["id"], "operator")
    settings.setenv("JayTestPilot_CI_SOURCES", json.dumps({
        platform: {"platform": platform, "project_id": project, "pipeline": "fixture",
                   "host": "ci.example.com", "account_id": ci["id"]}
        for platform in ("github", "jenkins")
    }))
    get_settings.cache_clear()
    assert client.post(path+"/publish", headers=admin, json={
        "project_id": project, "confirm_external": True,
    }).status_code == 409
    for _ in range(2):
        receipt = ok(client.post(path+"/publish", headers=admin, json={
            "project_id": project, "confirm_external": True,
        }), 200)
        assert receipt["external_issue"]["id"] == "ISSUE-1"
    assert upstream["count"] == 1 and upstream["attempts"] == 2
    for revision, status in enumerate(("IN_PROGRESS", "RESOLVED")):
        change = {"project_id": project, "revision": revision, "status": status,
                  "owner_id": user["id"], "note": "Fixture treatment"}
        updated = ok(client.put(path+"/lifecycle", headers=admin, json=change), 200)["lifecycle"]
        assert (updated["status"], updated["owner_id"], updated["revision"]) == (status, user["id"], revision + 1)
    close = {"project_id": project, "revision": 2, "verification_run_id": failed, "note": "Fixture closure"}
    assert client.post(path+"/close", headers=admin, json=close).status_code == 400
    for version in (2, 1):
        upstream["version"] = version
        synced = ok(client.post(path+"/sync", headers=admin, json={"project_id": project}), 200)
        assert synced["external_issue"] == {"id": "ISSUE-1", "status": "CLOSED", "version": 2}
        assert synced["lifecycle"]["status"] == "RESOLVED"
    closed = ok(client.post(path+"/close", headers=admin,
                            json={**close, "verification_run_id": passed}), 200)["lifecycle"]
    assert closed["status"] == "CLOSED" and closed["verification_run_id"] == passed
    records = ok(client.get(f"{ENTERPRISE}/organizations/{org}/audit", headers=admin,
                            params={"project_id": project}), 200)["items"]
    actions = [item["action"] for item in records if item["resource_ref"] == row["id"]]
    assert actions.count("defect.lifecycle") == 3
    assert actions.count("defect.external.failure") == 1
    assert actions.count("defect.external.reconciled") == 2
    assert upstream["token"] not in json.dumps(records)
    for platform in ("github", "jenkins"):
        url = f"{API}/ci-sources/{platform}/builds"
        event = {"project_id": project, "platform": platform, "pipeline": "fixture", "build": "1",
                 "commit": "a"*40, "build_url": "https://ci.example.com/build/1", "status": "PENDING"}
        ok(client.post(url, headers=bearer(ci_token), json=event), 200)
        result = {**event, "status": "FAILED", "evidence_url": "https://ci.example.com/build/1/artifacts"}
        first = ok(client.post(url, headers=bearer(ci_token), json=result), 200)
        assert ok(client.post(url, headers=bearer(ci_token), json=result), 200)["id"] == first["id"]
        assert client.post(url, headers=bearer(ci_token), json=event).status_code == 409
        assert client.post(url, headers=bearer(ci_token), json={**event, "project_id": other}).status_code == 403
        green = {**event, "build": "2", "build_url": "https://ci.example.com/build/2"}
        ok(client.post(url, headers=bearer(ci_token), json=green), 200)
        assert ok(client.post(url, headers=bearer(ci_token), json={**green, "status": "PASSED"}), 200)["status"] == "PASSED"


def test_model_policy_checks_actual_delivery(enterprise, provider, monkeypatch):
    client, bootstrap, settings, unique = enterprise
    base, upstream = provider
    label = unique("policy")
    _, admin, (project, _) = setup_org(client, bootstrap, label, label)
    task = make_task(client, admin, project, unique("policy-task"), monkeypatch)
    observed = []

    def reply(method, path, headers, raw):
        observed.append((path, json.loads(raw)["messages"][0]["content"]))
        if path.startswith("/local"):
            return 503, {}
        return 200, {"choices": [{"message": {"content": "ok"}}],
                     "usage": {"prompt_tokens": 5, "completion_tokens": 1}}

    upstream["reply"] = reply
    settings.setenv("JayTestPilot_MODEL_ROUTES", json.dumps({project: {
        "primary": {"kind": "gateway", "base_url": base + "/gateway", "model": "fixture-gateway"},
        "fallback": {"kind": "local", "base_url": base + "/local", "model": "fixture-local"},
        "daily_requests": 3, "allow_redacted_egress": True,
    }}))
    get_settings.cache_clear()

    def call(level, text, approved=False):
        return client.post(f"{API}/model-executions", headers={**admin, "Idempotency-Key": unique("policy")},
                           json={"task_id": task, "project_id": project, "text": text, "confirm_model_call": True,
                                 "data_level": level, "approve_redacted_egress": approved})

    for level, marker in (("unknown", "blocked"), ("L3", "blocked"), ("L0", "Cookie: blocked")):
        response = call(level, marker, True)
        assert response.status_code == 400 and "blocked" not in response.text
    assert not observed
    for level in ("L2", "L1"):
        denied = ok(call(level, "internal", level == "L2"), 200)
        assert denied["status"] == "FAILED" and not denied["approved_egress"]
    assert observed == [("/local/chat/completions", "internal")] * 2
    approved = ok(call("L1", "demo@example.invalid", True), 200)
    assert approved["status"] == "SUCCEEDED" and approved["approved_egress"]
    assert observed[-1] == ("/gateway/chat/completions", "[email]")


def test_enterprise_usage_and_fixture_bills(enterprise, provider, monkeypatch):
    client, bootstrap, settings, unique = enterprise
    base, upstream = provider
    label = unique("billing")
    _, admin, (project, _) = setup_org(client, bootstrap, label, label)
    task = make_task(client, admin, project, unique("billing-task"), monkeypatch)
    requests = []

    def reply(method, path, headers, raw):
        requests.append(path)
        return 200, {"id": f"fixture-{len(requests)}", "choices": [{"message": {"content": "ok"}}],
                     "usage": {"prompt_tokens": 10, "completion_tokens": 2,
                               "prompt_tokens_details": {"cached_tokens": 4}}}

    upstream["reply"] = reply

    def target(kind, currency, rates):
        return {"kind": kind, "base_url": base + "/" + kind, "model": "fixture-" + kind,
                "rate": {"currency": currency, "source": "synthetic",
                         "uncached_per_million": rates[0], "cached_per_million": rates[1],
                         "output_per_million": rates[2]}}

    settings.setenv("JayTestPilot_MODEL_ROUTES", json.dumps({project: {
        "primary": target("gateway", "CNY", ["1.25", "0.25", "2.5"]),
        "fallback": target("local", "USD", ["0.125", "0.025", "0.2525"]),
        "daily_requests": 2,
    }}))
    get_settings.cache_clear()

    def invoke(level, key):
        return client.post(f"{API}/model-executions", headers={**admin, "Idempotency-Key": key},
                           json={"task_id": task, "project_id": project, "text": "synthetic",
                                 "data_level": level, "confirm_model_call": True})

    scope = {"project_id": project}
    calls = f"{API}/model-calls"
    expected = []
    for number, (level, kind, currency, amount) in enumerate([
        ("L0", "gateway", "CNY", "0.00001350"),
        ("L2", "local", "USD", "0.00000136"),
    ], 1):
        key = unique("billing")
        result = ok(invoke(level, key), 200)
        assert result["status"] == "SUCCEEDED" and result["provider"] == kind
        rows = ok(client.get(calls, params=scope, headers=admin), 200)["items"]
        assert len(rows) == number
        row = next(item for item in rows if item["id"] == result["usage_id"])
        assert row["reference"] == result["id"] and row["task_id"] == task
        assert row["usage"]["uncached_input"] == 6 and row["usage"]["cached_input"] == 4
        assert row["usage"]["output"] == 2
        assert row["estimate"]["amount"] == amount and row["estimate"]["currency"] == currency
        receipt = f"fixture-{number}"
        assert result["provider_id_sha256"] == sha256(receipt.encode()).hexdigest()
        replay = ok(invoke(level, key), 200)
        assert replay["replay"] and replay["provider_id_sha256"] == result["provider_id_sha256"]
        line = {"receipt_line": receipt, "kind": "FIXTURE", "currency": currency,
                "amount": amount, "confirmed": True}
        line["evidence_sha256"] = sha256(json.dumps(line, sort_keys=True).encode()).hexdigest()
        url = f"{calls}/{row['id']}/bill"
        for _ in range(2):
            assert ok(client.post(url, params=scope, headers=admin, json=line), 200)["bill"] == line
        for source in ("ESTIMATE", "FIXTURE"):
            expected.append({"kind": source, "currency": currency, "amount": amount, "calls": 1})

    assert invoke("L0", unique("billing")).status_code == 409
    assert requests == ["/gateway/chat/completions", "/local/chat/completions"]
    today = utcnow().date()
    trend = ok(client.get(f"{API}/quality-trends", headers=admin, params={
        **scope, "start": today - timedelta(days=1), "end": today + timedelta(days=1),
    }), 200)["model_cost"]
    assert trend["calls"] == trend["uncollected"] == 2
    assert trend["amounts"] == sorted(expected, key=lambda item: (item["kind"], item["currency"]))



def test_local_failure_never_routes_restricted_data_to_gateway(enterprise, provider, monkeypatch):
    client, bootstrap, settings, unique = enterprise
    base, upstream = provider
    label = unique("offline")
    _, admin, (project, _) = setup_org(client, bootstrap, label, label)
    task = make_task(client, admin, project, unique("offline-task"), monkeypatch)
    paths = []

    def reply(method, path, headers, raw):
        paths.append(path)
        return 200, {"choices": [{"message": {"content": "ok"}}],
                     "usage": {"prompt_tokens": 3, "completion_tokens": 1,
                               "prompt_tokens_details": {"cached_tokens": 4}}}

    upstream["reply"] = reply
    # Reserve a loopback port without listening so the real transport gets a refusal.
    with socket.socket() as offline:
        offline.bind(("127.0.0.1", 0))
        for local in (f"http://127.0.0.1:{offline.getsockname()[1]}", base + "/invalid"):
            settings.setenv("JayTestPilot_MODEL_ROUTES", json.dumps({project: {
                "primary": {"kind": "local", "base_url": local, "model": "fixture-local"},
                "fallback": {"kind": "gateway", "base_url": base + "/gateway", "model": "fixture-remote"},
                "allow_redacted_egress": True, "daily_requests": 4,
            }}))
            get_settings.cache_clear()
            for level in ("L1", "L2"):
                result = ok(client.post(f"{API}/model-executions", headers={
                    **admin, "Idempotency-Key": unique("offline"),
                }, json={"task_id": task, "project_id": project, "text": "synthetic",
                         "data_level": level, "approve_redacted_egress": level == "L2",
                         "confirm_model_call": True}), 200)
                assert result["status"] == "FAILED" and "usage_id" not in result
                assert [item["target"] for item in result["attempts"]] == ["local"]
    assert paths == ["/invalid/chat/completions"] * 2
    assert not ok(client.get(f"{API}/model-calls", params={"project_id": project}, headers=admin), 200)["items"]


def test_restricted_model_transport_failures_and_interrupted_replay(enterprise, provider, monkeypatch):
    from threading import Event

    import requests
    from sqlalchemy import select

    from app.models import ModelInvocation

    client, bootstrap, settings, unique = enterprise
    base, upstream = provider
    label = unique("transport")
    _, admin, (project, _) = setup_org(client, bootstrap, label, label)
    task = make_task(client, admin, project, unique("transport-task"), monkeypatch)
    settings.setenv("JayTestPilot_MODEL_ROUTES", json.dumps({project: {
        "primary": {"kind": "local", "base_url": base + "/local", "model": "fixture-local"},
        "fallback": {"kind": "gateway", "base_url": base + "/gateway", "model": "fixture-gateway"},
        "daily_requests": 2,
    }}))
    get_settings.cache_clear()
    calls = []
    release = Event()

    def reply(method, path, headers, body):
        calls.append(path)
        if len(calls) == 1:
            release.wait(timeout=20)
        return 200, b"not-json"

    upstream["reply"] = reply
    original = requests.Session.request

    def short_timeout(self, *args, **kwargs):
        kwargs["timeout"] = (2, 0.5)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(requests.Session, "request", short_timeout)

    def invoke(key):
        return ok(client.post(f"{API}/model-executions", headers={**admin, "Idempotency-Key": key},
                              json={"project_id": project, "task_id": task, "text": "synthetic",
                                    "data_level": "L2", "confirm_model_call": True}), 200)

    first, second = unique("timeout"), unique("invalid")
    try:
        timed = invoke(first)
    finally:
        release.set()
    malformed = invoke(second)
    for result, reason in ((timed, "TIMEOUT"), (malformed, "INVALID_JSON")):
        assert result["status"] == "FAILED" and result["answer"] is None
        assert len(result["attempts"]) == 1
        attempt = result["attempts"][0]
        assert attempt["reason"] == reason and attempt["usage_status"] == "UNCONFIRMED"
        assert result["elapsed_ms"] >= attempt["elapsed_ms"]
    assert timed["elapsed_ms"] >= 450
    assert invoke(first)["attempts"] == timed["attempts"]
    with get_sessionmaker()() as session:
        row = session.scalar(select(ModelInvocation).where(ModelInvocation.id == malformed["id"]))
        row.result = {"status": "RUNNING", "task_id": task}
        row.created_at = utcnow() - timedelta(hours=1)
        session.commit()
    stale = invoke(second)
    assert stale["replay"] and stale["status"] == "UNKNOWN" and stale["id"] == malformed["id"]
    assert calls == ["/local/chat/completions"] * 2
    assert not ok(client.get(f"{API}/model-calls", headers=admin, params={"project_id": project}), 200)["items"]
