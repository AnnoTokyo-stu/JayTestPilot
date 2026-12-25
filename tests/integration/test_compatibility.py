"""Exercise the shared contract through protected routes and worker transactions."""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from sqlalchemy import select

from app.api.compatibility import Draft, Evidence, claim, finish
from app.core.errors import ApprovalRequired, Conflict, ProjectScopeMismatch
from app.db import get_sessionmaker
from app.models import AuditLog, Environment
from tests.integration.test_enterprise_access import (
    API,
    enterprise_fixture,  # noqa: F401
    ok,
    setup_org,
)

PATH = API + "/compatibility-runs"
FIXTURES = Path(__file__).parents[1] / "fixtures" / "phase5"


@pytest.mark.requires_db
@pytest.mark.parametrize(("kind", "suffix"), [("postman", "postman_collection.json"), ("jmeter", "jmx")])
def test_compatibility_manifest(enterprise, kind, suffix):
    client, bootstrap, _, unique = enterprise
    label = unique("manifest")
    _, admin, (project, other) = setup_org(client, bootstrap, label, label)
    env = ok(client.post(f"{API}/projects/{project}/environments", headers=admin, json={
        "name": unique("env"), "base_url": "http://sut-a:8001",
        "secret_refs": {"token": "env:PHASE_FIVE_KEY"},
    }), 201)
    body = {
        "project_id": project, "kind": kind, "environment_id": env["id"],
        "asset_sha256": sha256((FIXTURES / f"pass.{suffix}").read_bytes()).hexdigest(),
        "data_sha256": sha256((FIXTURES / "items.csv").read_bytes()).hexdigest(),
        "parameters_sha256": sha256(b"{}").hexdigest(),
    }
    row = ok(client.post(PATH, headers=admin, json=body), 201)
    run = row["run_id"]
    url = f"{PATH}/{run}"
    assert client.get(url, headers=admin, params={"project_id": other}).status_code == 403
    assert client.post(PATH, headers=admin, json={**body, "project_id": other}).status_code == 403
    approval = {"project_id": project, "digest": row["digest"]}
    assert client.post(url + "/approve", headers=admin, json={**approval, "project_id": other}).status_code == 403
    with get_sessionmaker()() as session, pytest.raises(ApprovalRequired):
        claim(session, run, Draft(**body))
    for _ in range(2):
        assert ok(client.post(url + "/approve", headers=admin, json=approval), 200)["state"] == "APPROVED"
    for field in ("asset_sha256", "parameters_sha256", "data_sha256"):
        changed = {**body, field: "0" * 64}
        with get_sessionmaker()() as session, pytest.raises(ApprovalRequired):
            claim(session, run, Draft(**changed))
        new = ok(client.post(PATH, headers=admin, json=changed), 201)
        assert new["state"] == "PENDING_REVIEW"
        assert client.post(f"{PATH}/{new['run_id']}/approve", headers=admin, json=approval).status_code == 409
    with get_sessionmaker()() as session:
        claim(session, run, Draft(**body))
        session.commit()
    evidence = Evidence(state="SUCCEEDED", attachments={"report": sha256(b"sample").hexdigest()})
    with get_sessionmaker()() as session:
        with pytest.raises(ProjectScopeMismatch):
            finish(session, other, run, evidence, {"report": b"sample"})
        finish(session, project, run, evidence, {"report": b"sample"})
        finish(session, project, run, evidence, {"report": b"sample"})
        with pytest.raises(Conflict):
            changed_result = Evidence(state="FAILED", attachments=evidence.attachments)
            finish(session, project, run, changed_result, {"report": b"sample"})
        session.commit()
    stale = ok(client.post(PATH, headers=admin, json=body), 201)
    assert stale["asset_id"] == row["asset_id"]
    with get_sessionmaker()() as session:
        session.get(Environment, env["id"]).version += 1
        session.commit()
        logs = session.scalars(select(AuditLog).where(AuditLog.resource_ref == run)).all()
        assert logs and "PHASE_FIVE_KEY" not in json.dumps([log.details for log in logs])
    assert client.post(f"{PATH}/{stale['run_id']}/approve", headers=admin,
                       json={**approval, "digest": stale["digest"]}).status_code == 409
    attachment = url + "/attachments/report"
    assert client.get(attachment, headers=admin, params={"project_id": other}).status_code == 403
    assert client.get(attachment, headers=admin, params={"project_id": project}).content == b"sample"
    result = ok(client.get(url, headers=admin, params={"project_id": project}), 200)
    assert result["evidence"] == evidence.model_dump()
    assert "PHASE_FIVE_KEY" not in json.dumps(result)
