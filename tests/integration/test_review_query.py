"""Trace two independent business queries from source through human review."""

import base64
import json
from pathlib import Path

import pytest

from tests.integration.test_flow_preflight import _project
from tests.integration.test_knowledge import _index, _review, _search
from tests.integration.test_web_assets import V1, _expect, _import

FIXTURES = Path(__file__).parents[1] / "fixtures" / "phase6"


@pytest.mark.requires_db
@pytest.mark.parametrize("domain,path,field", [
    ("library", "/books/42", "available"), ("parking", "/spaces/17", "vacant"),
])
def test_review_query(live_api, unique, domain, path, field):
    project = _project(live_api, unique)
    params = {"project_id": project}
    text = (FIXTURES / f"{domain}.txt").read_text()
    image = base64.b64encode((FIXTURES / f"{domain}.png").read_bytes()).decode()
    doc = _import(live_api, project, domain, "txt", text)
    scan = _import(live_api, project, domain, "png", image)
    assert scan["revision"] == 2
    assert [s["text"] for s in scan["segments"]] == text.splitlines(), scan["segments"]
    for i, segment in enumerate(scan["segments"]):
        x, y, w, h = map(int, segment["location"].split(":")[1].split(","))
        assert 0 <= x < x+w <= 1250 and 76*i <= y < y+h <= 76*(i+1)+22
        assert 0 <= segment["confidence"] <= 100
    indexed = _index(live_api, project, scan["id"])
    query = "Book availability" if domain == "library" else "Parking space"
    assert not _search(live_api, project, query)["items"]
    _review(live_api, project, indexed["id"])
    match = _search(live_api, project, query)["items"][0]
    assert match["asset_id"] == scan["id"] and match["location"] == scan["segments"][2]["location"]
    cases = [d["requirements"][0]["cases"][0] for d in (doc, scan)]
    items = [{"version_id": c["id"], "decision": "APPROVED"} for c in cases]

    def review(entries, code=200):
        return _expect(live_api.post(f"{V1}/case-batches/review", params=params, json={"items": entries}), code)

    review([items[0], items[0]], 400)
    first = review(items)
    assert first["results"][0]["ok"] and first["results"][1]["code"] == "VALIDATION_ERROR"
    reviewed = review([{**items[1], "confirmation": "原图与查询及预期一致"}])
    assert reviewed["results"][0]["ok"] and reviewed["batch_id"] != first["batch_id"]
    env = _expect(live_api.post(f"{V1}/projects/{project}/environments",
                               json={"name": "review", "base_url": "http://sut-a:8001"}), 201)
    for source, case in zip((doc, scan), cases, strict=True):
        url = f"{V1}/test-case-versions/{case['id']}/collection-draft"
        draft = _expect(live_api.get(url, params=params), 200)
        assert draft["document_sha256"] == source["sha256"]
        assert draft["source_location"] == source["segments"][2]["location"]
        item = json.loads(draft["source"])["item"][0]
        assert item["request"] == {"method": "GET", "url": "{{base}}" + path}
        assert f"json().{field}).to.eql(" in item["event"][0]["script"]["exec"][0]
        assert draft["csv"] == "expected\nYES\n"
        payload = {key: draft[key] for key in ("kind", "source", "csv")}
        run = _expect(live_api.post(f"{V1}/compatibility-runs/import",
                      json={**params, **payload, "environment_id": env["id"]}), 201)
        assert run["state"] == "PENDING_REVIEW"
    other = _project(live_api, unique)
    assert live_api.get(url, params={"project_id": other}).status_code == 403
    update = {k: cases[0][k] for k in ("title", "steps", "scenario", "expected", "data")}
    update["steps"] = ["GET /../private"]
    revised = _expect(live_api.patch(f"{V1}/test-case-versions/{cases[0]['id']}", params=params, json=update), 201)
    assert revised["revision"] == 2
    errors = review([items[0], {**items[1], "version_id": revised["id"]}])["results"]
    assert [r["code"] for r in errors] == ["CONFLICT", "VALIDATION_ERROR"]


def test_scan_ocr_offline(monkeypatch):
    from app import knowledge_materials, prd
    from app.core.errors import Conflict

    def unavailable(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(knowledge_materials.subprocess, "run", unavailable)
    image = base64.b64encode((FIXTURES / "library.png").read_bytes()).decode()
    with pytest.raises(Conflict, match="OCR"):
        prd.parse_document(prd.DocumentImport(project_id="project", source="page", format="png", content=image))
