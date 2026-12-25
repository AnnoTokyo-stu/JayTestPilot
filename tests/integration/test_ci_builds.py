import hashlib
import json
import secrets
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import get_settings
from app.main import app


def test_ci_sources_report_and_keep_project_scope(client, unique, monkeypatch):
    project = client.post("/api/v1/projects", json={"name": unique("ci")}).json()["id"]
    other = client.post("/api/v1/projects", json={"name": unique("other")}).json()["id"]
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    config = {platform: {
        "project_id": project, "platform": platform, "pipeline": "org/product/ci",
        "host": "builds.example.test", "sha256": token_hash,
    } for platform in ("github", "jenkins")}
    monkeypatch.setattr(get_settings(), "ci_sources", SecretStr(json.dumps(config)))
    headers = {"Authorization": f"Bearer {token}"}
    url = "/api/v1/ci-sources/github/builds"
    pending = {
        "project_id": project, "platform": "github", "pipeline": "org/product/ci",
        "build": "1", "commit": "a1b2c3d", "status": "PENDING",
        "build_url": "https://builds.example.test/builds/1",
    }
    assert client.post(url, json=pending).status_code == 401
    assert client.post(url, json={**pending, "project_id": other}, headers=headers).status_code == 403
    assert client.post(url, json={**pending, "status": "invalid"}, headers=headers).status_code == 400
    assert client.post(url, json={**pending, "build_url": "https://wrong.test/"},
                       headers=headers).status_code == 400
    started = client.post(url, json=pending, headers=headers)
    assert started.status_code == 200, started.text
    final = {**pending, "status": "PASSED",
             "junit": {"tests": 3, "failures": 0, "skipped": 1, "errors": 0}}

    for counter in ("failures", "errors"):
        inconsistent = {**final, "junit": {**final["junit"], counter: 1}}
        assert client.post(url, json=inconsistent, headers=headers).status_code == 400

    def submit(_index):
        with TestClient(app) as independent:
            return independent.post(url, json=final, headers=headers)

    with ThreadPoolExecutor(max_workers=4) as executor:
        responses = list(executor.map(submit, range(4)))
    assert all(response.status_code == 200 for response in responses)
    assert {response.json()["id"] for response in responses} == {started.json()["id"]}
    assert client.post(url, json={**final, "status": "CANCELLED"}, headers=headers).status_code == 409
    cancelled = client.post(url, json={**pending, "build": "2", "status": "CANCELLED"},
                            headers=headers)
    assert cancelled.status_code == 200
    failed = client.post("/api/v1/ci-sources/jenkins/builds", headers=headers, json={
        **pending, "platform": "jenkins", "status": "FAILED",
    })
    assert failed.status_code == 200
    rows = client.get("/api/v1/ci-builds", params={"project_id": project}).json()["items"]
    assert {row["status"] for row in rows} == {"PASSED", "FAILED", "CANCELLED"}
    assert client.get("/api/v1/ci-builds", params={"project_id": other}).json()["items"] == []
