import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from api_testing.generate import cases_for, render
from api_testing.openapi import load
from api_testing.orders import CreateOrder, app, create_order, get_payments, pay_order


def test_contract_formats_and_spec_derived_boundaries(tmp_path: Path) -> None:
    document = deepcopy(app.openapi())
    limits = document["components"]["schemas"]["CreateOrder"]["properties"]["quantity"]
    limits.update(minimum=2.5, maximum=17.0)
    json_path = tmp_path / "openapi.json"
    yaml_path = tmp_path / "openapi.yaml"
    json_path.write_text(json.dumps(document), encoding="utf-8")
    yaml_path.write_text(yaml.safe_dump(document), encoding="utf-8")
    contract = load(json_path)
    assert contract == load(yaml_path)
    assert len(contract["operations"]) == 5
    assert contract["security_schemes"]["OrderDemoBearer"]["scheme"] == "bearer"
    cases = cases_for(contract)
    assert cases["minimum_quantity"][0]["body"]["quantity"] == 3
    assert cases["maximum_quantity"][0]["body"]["quantity"] == 17
    assert cases["quantity_above_maximum"][0]["body"]["quantity"] == 18
    assert type(cases["maximum_quantity"][0]["body"]["quantity"]) is int
    assert render(contract, cases) == render(load(yaml_path), cases)


def test_external_references_rejected_before_validation(tmp_path: Path) -> None:
    document = deepcopy(app.openapi())
    document["components"]["schemas"]["Order"] = {"$ref": "https://example.test/schema.json"}
    path = tmp_path / "openapi.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(ValueError, match="same-document"):
        load(path)


def test_concurrent_payment_replay_has_one_result() -> None:
    order = create_order(CreateOrder(sku="fixture-item", quantity=1))
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(pay_order, order.id, "concurrent-fixture")
        second = workers.submit(pay_order, order.id, "concurrent-fixture")
        assert first.result().id == second.result().id
        assert len(get_payments(order.id)) == 1
