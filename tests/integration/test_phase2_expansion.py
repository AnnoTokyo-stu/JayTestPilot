from base64 import b64encode
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageFont

from tests.integration.test_flow_preflight import _create, _preflight, _prepare
from tests.integration.test_knowledge import ROOT as KNOWLEDGE
from tests.integration.test_knowledge import _review, _search
from tests.integration.test_skills import ROOT as SKILLS
from tests.integration.test_skills import action, publish
from tests.integration.test_web_assets import V1, _expect, _project

pytestmark = pytest.mark.requires_db
CALLS = f"{V1}/model-calls"


def test_structured_materials_ocr_and_source_history(live_api, unique):
    project, other = _project(live_api, unique), _project(live_api, unique)
    scope = {"project_id": project}

    def upload(kind, source, payload, code=201):
        return _expect(
            live_api.post(
                f"{KNOWLEDGE}/materials",
                params=scope,
                json={
                    "kind": kind,
                    "source": source,
                    "payload": payload,
                },
            ),
            code,
        )

    def lookup(term):
        return _search(live_api, project, term)["items"]

    image = Image.new("RGB", (560, 140), "white")
    ImageDraw.Draw(image).text(
        (24, 36), "SHIPMENT PORTAL", fill="black", font=ImageFont.load_default(size=44)
    )
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    original = buffer.getvalue()
    screenshot = {
        "image_base64": b64encode(original).decode(),
        "notes": [{"text": "portal_annotation", "region": [15, 20, 510, 115]}],
    }
    schema = {"tables": [{"name": "orders", "columns": [{"name": "total", "type": "numeric"}]}]}
    defects = {
        "defects": [
            {
                "id": "BUG-101",
                "title": "Missing tracking",
                "status": "closed",
                "steps": ["Open shipment"],
                "conclusion": "Tracking restored",
            }
        ]
    }
    assets = [
        upload("DB_SCHEMA", "Order data", schema),
        upload("DEFECTS", "Issue history", defects),
        upload("SCREENSHOT", "Shipping UI", screenshot),
    ]
    assert upload("SCREENSHOT", "Shipping UI", screenshot)["id"] == assets[-1]["id"]
    invalid = screenshot | {"notes": [{"text": "Invalid", "region": [0, 0, 999, 999]}]}
    upload("SCREENSHOT", "Shipping UI", invalid, code=400)
    for source, term in zip(assets, ("orders.total", "BUG-101", "SHIPMENT PORTAL"), strict=True):
        assert source["index_status"] == "READY", source
        assert not lookup(term)
        _review(live_api, project, source["id"])
        match = next(
            item
            for item in lookup(term)
            if item["knowledge_id"] == source["id"] and term in item["excerpt"]
        )
        assert match["location"]
    picture = assets[-1]
    match = next(
        item for item in lookup("portal_annotation") if item["knowledge_id"] == picture["id"]
    )
    assert match["location"] == "region:15,20,510,115"
    image_url = f"{KNOWLEDGE}/materials/{picture['asset_id']}/image"
    result = live_api.get(image_url, params=scope)
    assert result.status_code == 200 and result.content == original
    _expect(live_api.get(image_url, params={"project_id": other}), 403)
    updated = {"tables": [{"name": "orders", "columns": [{"name": "total", "type": "decimal"}]}]}
    new = upload("DB_SCHEMA", "Order data", updated)
    _review(live_api, project, new["id"])
    assert {
        item["knowledge_id"] for item in lookup("orders.total") if item["kind"] == "DB_SCHEMA"
    } == {new["id"]}
    old_url = f"{KNOWLEDGE}/materials/{assets[0]['asset_id']}"
    assert _expect(live_api.get(old_url, params=scope), 200)["payload"] == schema
    _review(live_api, project, new["id"], action="WITHDRAW")
    assert not any(item["kind"] == "DB_SCHEMA" for item in lookup("orders.total"))


def test_model_cost_lock_dedup_estimate_and_trends(live_api, unique):
    project, other = _project(live_api, unique), _project(live_api, unique)
    scope = {"project_id": project}
    today = datetime.now(UTC)
    sample = {"key": "order.1", "observations": {}, "proof": {}}
    evaluation = _expect(
        live_api.post(
            f"{V1}/agent-evaluations",
            params=scope,
            json={
                "dataset": "phase2-evaluation-v1",
                "rule_version": "agent-eval-1",
                "session": unique("fixture"),
                "revision": "cost-test",
                "environment": "phase2-local-synthetic",
                "samples": [sample],
            },
        ),
        201,
    )
    payload = {
        "provider": "fixture-provider",
        "model": "fixture-model",
        "reference": "fixture:1",
        "observed_at": today.isoformat(),
        "uncached_input": 1_000_000,
        "cached_input": 100_000,
        "output": 200_000,
        "cache_write": 500_000,
        "evidence_sha256": "1" * 64,
        "evaluation_id": evaluation["id"],
        "sample_key": "order.1",
        "rate": {
            "currency": "USD",
            "uncached_per_million": "2",
            "cached_per_million": "1",
            "cache_write_per_million": "0.2",
            "output_per_million": "5",
            "source": "Synthetic rate card",
        },
    }

    def record(body, status, params=scope):
        return _expect(live_api.post(CALLS, params=params, json=body), status)

    one = record(payload, 201)
    assert one["estimate"]["amount"] == "3.20000000" and one["bill"] is None
    assert record(payload, 201)["id"] == one["id"]
    record(payload | {"output": 8}, 409)
    record(payload, 403, {"project_id": other})
    record(payload | {"sample_key": "missing"}, 400)
    two = record(payload | {"reference": "fixture:2", "rate": None}, 201)
    receipt = {
        "receipt_line": "fixture:invoice-1",
        "amount": "0.0012",
        "currency": "CNY",
        "kind": "FIXTURE",
        "confirmed": True,
        "evidence_sha256": "2" * 64,
    }

    def bill(row, body, status):
        return _expect(live_api.post(f"{CALLS}/{row['id']}/bill", params=scope, json=body), status)

    bill(one, receipt | {"confirmed": False}, 400)
    settled = bill(one, receipt, 200)
    assert bill(one, receipt, 200) == settled
    bill(two, receipt, 409)
    assert {row["id"] for row in _expect(live_api.get(CALLS, params=scope), 200)["items"]} == {
        one["id"],
        two["id"],
    }
    detail = _expect(live_api.get(f"{V1}/agent-evaluations/{evaluation['id']}", params=scope), 200)
    cost = detail["cost"]
    assert cost["samples"]["order.1"]["calls"] == 2
    assert cost["uncollected"] == 2 and {item["kind"] for item in cost["amounts"]} == {
        "ESTIMATE",
        "FIXTURE",
    }
    params = scope | {
        "start": (today - timedelta(days=1)).date(),
        "end": (today + timedelta(days=1)).date(),
    }
    trend = _expect(live_api.get(f"{V1}/quality-trends", params=params), 200)["model_cost"]
    assert trend["amounts"] == cost["amounts"] and sum(p["calls"] for p in trend["periods"]) == 2


def test_api_testing_skill_validates_pinned_preflight(live_api, unique):
    project, environment, draft = _prepare(live_api, unique)
    checks = ["PINNED_CONTRACT", "HTTP_EXPECTATION", "BUSINESS_ASSERTION"]
    body = {
        "project_id": project,
        "key": "generic-api",
        "title": "Generic API testing",
        "kind": "API_TESTING",
    }
    incomplete = _expect(live_api.post(SKILLS, json=body | {"checks": checks[:-1]}), 201)
    assert not action(live_api, project, incomplete, "validate")["validation"]["passed"]
    publish(live_api, project, incomplete, status=409)
    skill = _expect(live_api.post(SKILLS, json=body | {"checks": checks}), 201)
    assert action(live_api, project, skill, "validate")["validation"]["passed"]
    publish(live_api, project, skill)
    for expected in (True, False):
        if not expected:
            for step in draft["steps"]:
                step["assertions"] = []
            draft["name"] = "no-business-assertion"
        flow = _create(live_api, draft)
        preflight = _preflight(live_api, project, environment, flow)
        usage = action(live_api, project, skill, "uses", {"target_id": preflight["id"]})
        assert usage["result"]["passed"] == expected, usage
