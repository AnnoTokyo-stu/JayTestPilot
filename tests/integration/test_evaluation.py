from copy import deepcopy

import pytest

from app.evaluation_rules import DATASETS, RULE_VERSION, question_bank
from tests.integration.test_flow_preflight import _project

ROOT = "/api/v1/agent-evaluations"
pytestmark = pytest.mark.requires_db


def payload(dataset, name):
    return {
        "dataset": dataset, "rule_version": RULE_VERSION, "session": name, "revision": "fixture",
        "environment": "phase2-local-synthetic", "samples": [
            {"key": key, "observations": {field: check.expected for field, check in criteria.items()},
             "proof": {"采集样本": "1" * 64}}
            for key, (_, _, criteria) in question_bank(dataset).items()
        ],
    }


def test_project_history_idempotency_comparison_and_actual_failure(live_api, unique):
    project = _project(live_api, unique)
    other = _project(live_api, unique)
    scope = {"project_id": project}

    def submit(body):
        response = live_api.post(ROOT, params=scope, json=body)
        assert response.status_code == 201, response.text
        return response.json()

    baseline = payload(DATASETS[0], "baseline")
    first = submit(baseline)
    reordered = deepcopy(baseline)
    reordered["samples"].reverse()
    assert submit(reordered)["id"] == first["id"]
    updated = payload(DATASETS[1], "changed")
    changed = next(sample for sample in updated["samples"] if sample["key"] == "order.1")
    changed["observations"]["assertions"] = 0
    item = submit(updated)
    assert item["task"] == {"passed": 23, "total": 24}
    response = live_api.get(f"{ROOT}/{item['id']}", params={**scope, "baseline_id": first["id"]})
    assert response.status_code == 200
    detail = response.json()
    assert detail["comparison"]["comparable"] == 18
    assert detail["comparison"]["changes"]["order.1"] == "REGRESSED"
    assert detail["comparison"]["changes"]["login_locator"] == "NEW"
    row = next(row for row in detail["rows"] if row["key"] == "order.1")
    assert row["proof"] and not next(check for check in row["checks"] if check["key"] == "assertions")["passed"]
    proof = f"{ROOT}/{item['id']}/samples/order.1"
    assert live_api.get(proof, params=scope).json()["proof"] == row["proof"]
    assert live_api.get(proof, params={"project_id": other}).status_code == 404
    assert live_api.get(f"{ROOT}/{item['id']}", params={"project_id": other}).status_code == 404
    assert len(live_api.get(ROOT, params=scope).json()["items"]) == 2


def test_missing_observations_and_evidence_fail_closed(live_api, unique):
    scope = {"project_id": _project(live_api, unique)}
    body = payload(DATASETS[1], "incomplete")
    body["samples"] = [sample for sample in body["samples"] if sample["key"] != "untrusted_document"]
    body["samples"][0]["proof"] = {}
    response = live_api.post(ROOT, params=scope, json=body)
    assert response.status_code == 201, response.text
    result = response.json()
    assert result["gate_failed"]
    assert result["task"] == {"passed": 22, "total": 24}
    body["samples"].append(body["samples"][0])
    assert live_api.post(ROOT, params=scope, json=body).status_code == 400
