"""P1-04 acceptance against Compose PostgreSQL and the synthetic order contract."""

import json
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import httpx

from app.mcp.tools import tool_get_preflight_status
from tests.conftest import sut_a_url

FLOW = "/api/v1/api-business-flows"
PREFLIGHT = "/api/v1/preflight-runs"


def _project(client, unique):
    response = client.post("/api/v1/projects", json={"name": unique("flow")})
    assert response.status_code == 201
    return response.json()["id"]


def _prepare(client, unique, *, confirm=True):
    project = _project(client, unique)
    base = sut_a_url()
    response = client.post(
        f"/api/v1/projects/{project}/environments",
        json={
            "name": "synthetic",
            "base_url": base,
            "secret_refs": {"order": "env:P104_ORDER_TOKEN"},
        },
    )
    assert response.status_code == 201
    environment = response.json()["id"]
    document = httpx.get(f"{base}/openapi.json", trust_env=False)
    document.raise_for_status()
    result = client.post(
        "/api/v1/api-specs",
        json={
            "project_id": project,
            "source": "orders",
            "format": "json",
            "content": document.text,
        },
    )
    assert result.status_code == 201
    nodes = {
        node["operation_id"]: node["id"]
        for node in client.get(
            "/api/v1/api-endpoints",
            params={
                "project_id": project,
                "api_spec_id": result.json()["id"],
            },
        ).json()
    }
    deps = {}
    for operation in ("get_order", "cancel_order", "pay_order", "get_payments"):
        result = client.post(
            "/api/v1/api-dependencies",
            json={
                "project_id": project,
                "source_endpoint_id": nodes["create_order"],
                "target_endpoint_id": nodes[operation],
                "mapping": {"path.orderId": "$response.body#/id"},
            },
        )
        assert result.status_code == 201
        deps[operation] = result.json()["id"]
        if confirm:
            result = client.post(
                f"/api/v1/api-dependencies/{deps[operation]}/review",
                params={"project_id": project},
                json={"decision": "CONFIRMED"},
            )
            assert result.status_code == 200

    def step(key, operation, status, *, inputs=None, assertions=None):
        bindings = {
            "header.Authorization": {
                "source": "secret",
                "name": "order",
                "scheme": "bearer",
            }
        }
        if operation in deps:
            bindings["path.orderId"] = {
                "source": "step",
                "step": "created",
                "pointer": "/id",
                "dependency_id": deps[operation],
            }
        return {
            "key": key,
            "operation_id": nodes[operation],
            "expected_status": status,
            "inputs": bindings | (inputs or {}),
            "assertions": assertions or [],
        }

    draft = {
        "project_id": project,
        "name": "order-flow",
        "fixtures": {
            "sku": "fixture-sku",
            "quantity": 1,
            "payment_attempt": "synthetic-unique-attempt",
        },
        "steps": [
            step(
                "created",
                "create_order",
                201,
                inputs={
                    "body.sku": {"source": "fixture", "name": "sku"},
                    "body.quantity": {"source": "fixture", "name": "quantity"},
                },
                assertions=[{"pointer": "/status", "equals": "PENDING"}],
            ),
            step("read", "get_order", 200),
            step("cancel", "cancel_order", 200),
            step(
                "reject_payment",
                "pay_order",
                409,
                inputs={
                    "header.Idempotency-Key": {
                        "source": "fixture",
                        "name": "payment_attempt",
                    }
                },
            ),
            step(
                "final_order",
                "get_order",
                200,
                assertions=[{"pointer": "/status", "equals": "CANCELLED"}],
            ),
            step(
                "payments",
                "get_payments",
                200,
                assertions=[{"pointer": "", "equals": []}],
            ),
        ],
    }
    return project, environment, draft


def _create(client, draft):
    response = client.post(FLOW, json=draft)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _preflight(client, project, environment, flow, **options):
    response = client.post(
        PREFLIGHT,
        json={
            "project_id": project,
            "environment_id": environment,
            "flow_id": flow,
            **options,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def _review(client, project, run, decision="APPROVE", digest=None):
    return client.post(
        f"{PREFLIGHT}/{run['id']}/review",
        params={"project_id": project},
        json={"decision": decision, "digest": digest or run["digest"]},
    )


def test_order_static_script_is_deterministic_and_review_resumes_in_new_process(
    client, unique, tmp_path, monkeypatch
):
    def no_probe(_):
        raise AssertionError("static preflight attempted network access")

    monkeypatch.setattr("app.flow_services._probe_connectivity", no_probe)
    project, environment, draft = _prepare(client, unique)
    flow = _create(client, draft)
    first = _preflight(client, project, environment, flow)
    again = _preflight(client, project, environment, flow)
    assert first["status"] == "PASSED" and first["approval_status"] == "PENDING_REVIEW"
    assert (
        first["script_sha256"] == again["script_sha256"]
        and first["digest"] != again["digest"]
    )
    assert _review(client, project, first, digest=again["digest"]).status_code == 409
    assert (
        tool_get_preflight_status(project, first["id"])["approval_status"]
        == "PENDING_REVIEW"
    )
    assert first["ir"]["steps"][3]["expected_status"] == 409
    artifact = client.get(
        f"{PREFLIGHT}/{first['id']}/script", params={"project_id": project}
    )
    assert (
        artifact.status_code == 200
        and artifact.headers["x-script-sha256"] == first["script_sha256"]
    )
    script = tmp_path / "test_generated_order_flow.py"
    script.write_text(artifact.text, encoding="utf-8")
    check = subprocess.run(
        [sys.executable, "-m", "ruff", "check", str(script)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert check.returncode == 0, check.stdout + check.stderr
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", str(script)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert collected.returncode == 0 and "1 test collected" in collected.stdout, (
        collected.stdout + collected.stderr
    )

    # A new process reconstructs the graph and reads its checkpoint from PostgreSQL.
    runner = """
import json, sys
from fastapi.testclient import TestClient
from app.main import app
project, run, digest = sys.argv[1:]
with TestClient(app) as client:
    response = client.post(f'/api/v1/preflight-runs/{run}/review', params={'project_id': project},
                           json={'decision': 'APPROVE', 'digest': digest})
    response.raise_for_status()
    print(json.dumps(response.json()['approval_status']))
"""
    resumed = subprocess.run(
        [sys.executable, "-c", runner, project, first["id"], first["digest"]],
        cwd=Path.cwd(),
        check=False,
        capture_output=True,
        text=True,
    )
    assert (
        resumed.returncode == 0
        and json.loads(resumed.stdout.splitlines()[-1]) == "APPROVED"
    ), resumed.stderr
    result = client.get(
        f"{PREFLIGHT}/{first['id']}", params={"project_id": project}
    ).json()
    assert (
        result["decision"]["digest"] == first["digest"]
        and result["decision"]["reviewer"] == "local-operator"
    )
    assert _review(client, project, first).json()["decision"] == result["decision"]


def test_static_preflight_rejects_missing_fixture_wrong_type_and_unconfirmed_mapping(
    client, unique
):
    project, environment, draft = _prepare(client, unique, confirm=False)
    unsafe = deepcopy(draft)
    unsafe["steps"][0]["inputs"]["header.Authorization"] = {
        "source": "literal",
        "value": "synthetic-inline-value",
    }
    assert client.post(FLOW, json=unsafe).status_code == 400
    cases = [
        ("missing", "undefined fixture"),
        ("wrong type", "input type does not match"),
        (1, "confirmed dependency"),
    ]
    for value, message in cases:
        invalid = deepcopy(draft)
        if value == "missing":
            del invalid["fixtures"]["quantity"]
        else:
            invalid["fixtures"]["quantity"] = value
        flow = _create(client, invalid)
        report = _preflight(client, project, environment, flow)
        assert report["status"] == "FAILED" and report["ir"] is None, report
        assert (
            message in report["issues"][0]["message"]
            and report["approval_status"] == "UNAVAILABLE"
        )


def test_connectivity_requires_explicit_authorization(client, unique, monkeypatch):
    project, environment, draft = _prepare(client, unique)
    flow = _create(client, draft)
    with monkeypatch.context() as patch:

        def no_probe(_):
            raise AssertionError("an unauthorized network probe was attempted")

        patch.setattr("app.flow_services._probe_connectivity", no_probe)
        report = _preflight(client, project, environment, flow, mode="CONNECTIVITY")
        assert (
            report["status"] == "BLOCKED"
            and report["issues"][0]["code"] == "CONNECTIVITY_NOT_AUTHORIZED"
        )
    allowed = _preflight(
        client,
        project,
        environment,
        flow,
        mode="CONNECTIVITY",
        authorize_connectivity=True,
    )
    assert (
        allowed["status"] == "PASSED" and allowed["approval_status"] == "PENDING_REVIEW"
    )


def test_rejection_recheck_and_stale_environment_or_flow_refuse_approval(
    client, unique
):
    project, environment, draft = _prepare(client, unique)
    flow = _create(client, draft)
    first = _preflight(client, project, environment, flow)
    rejected = _review(client, project, first, decision="REJECT")
    assert (
        rejected.status_code == 200 and rejected.json()["approval_status"] == "REJECTED"
    )
    assert _review(client, project, first).status_code == 409
    next_run = _preflight(client, project, environment, flow)
    assert _review(client, _project(client, unique), next_run).status_code == 403
    result = client.patch(
        f"/api/v1/environments/{environment}",
        params={"project_id": project},
        json={"variables": {"fixture_revision": "changed"}},
    )
    assert result.status_code == 200 and result.json()["version"] == 2
    assert _review(client, project, next_run).status_code == 409
    assert (
        client.get(
            f"{PREFLIGHT}/{next_run['id']}", params={"project_id": project}
        ).json()["approval_status"]
        == "STALE"
    )
    after_environment = _preflight(client, project, environment, flow)
    draft["fixtures"]["quantity"] = 2
    revision = _create(client, draft)
    assert _review(client, project, after_environment).status_code == 409
    fresh = _preflight(client, project, environment, revision)
    assert _review(client, project, fresh).json()["approval_status"] == "APPROVED"
