"""Compile a validated Order Demo contract into Requests/Pytest cases."""

import argparse
import ast
import json
import math
from pathlib import Path
from pprint import pformat

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from api_testing.openapi import load, resolve

SCENARIO_SKU = "demo-apple"


def step(operation: str, status: int, **details: object) -> dict:
    return {"operation": operation, "http": status, **details}


def cases_for(contract: dict) -> dict[str, list[dict]]:
    operations = contract["operations"]
    schema_root = {"components": {"schemas": contract["schemas"]}}
    create = operations["create_order"]
    request = resolve(schema_root, create["request_body"]["content"]["application/json"]["schema"])
    assert {"sku", "quantity"} <= set(request["required"]), "Order contract must require SKU and quantity"
    quantity = resolve(schema_root, request["properties"]["quantity"])
    low, high = math.ceil(quantity["minimum"]), math.floor(quantity["maximum"])
    assert quantity["type"] == "integer" and low <= high, "Expected bounded integer quantity"
    assert any(
        contract["security_schemes"][name].get("scheme", "").lower() == "bearer"
        for requirement in create["security"]
        for name in requirement
    ), "Order contract must document bearer authentication"
    pay_key = next(
        item["name"] for item in operations["pay_order"]["parameters"]
        if item["in"] == "header" and item["name"].lower() == "idempotency-key"
    )

    def create_pending(amount: int) -> dict:
        return step(
            "create_order", 201, body={"sku": SCENARIO_SKU, "quantity": amount},
            equals={"sku": SCENARIO_SKU, "quantity": amount, "status": "PENDING"},
            capture={"id": "orderId"},
        )

    def pay(key: str) -> dict:
        return step(
            "pay_order", 200, headers={pay_key: key},
            equals={"status": "SUCCEEDED", "order_id": {"ref": "orderId"}},
            capture={"id": "paymentId"},
        )

    nominal = low + (high - low) // 2
    create_body = {"sku": SCENARIO_SKU, "quantity": nominal}
    cancelled = step("cancel_order", 200, equals={"status": "CANCELLED", "id": {"ref": "orderId"}})
    stays_cancelled = step("get_order", 200, equals={"status": "CANCELLED", "id": {"ref": "orderId"}})
    paid = step("get_order", 200, equals={"status": "PAID", "id": {"ref": "orderId"}})
    payment_evidence = step("get_payments", 200, count=1, first={
        "id": {"ref": "paymentId"}, "order_id": {"ref": "orderId"}, "status": "SUCCEEDED",
    })
    out = {
        "create_pending": [
            create_pending(nominal),
            step("get_order", 200, equals={"status": "PENDING", "quantity": nominal, "id": {"ref": "orderId"}}),
        ],
        "missing_quantity": [step("create_order", 422, body={"sku": SCENARIO_SKU}, invalid_field="quantity")],
        "minimum_quantity": [create_pending(low)],
        "maximum_quantity": [create_pending(high)],
        "quantity_below_minimum": [step("create_order", 422, body=create_body | {"quantity": low - 1}, invalid_field="quantity")],
        "quantity_above_maximum": [step("create_order", 422, body=create_body | {"quantity": high + 1}, invalid_field="quantity")],
        "invalid_quantity_type": [step("create_order", 422, body=create_body | {"quantity": str(nominal)}, invalid_field="quantity")],
        "missing_token": [step("create_order", 401, body=create_body, auth=False, equals={"detail": "bearer_required"})],
        "cancel_order": [create_pending(nominal), cancelled, stays_cancelled],
        "pay_cancelled_order": [
            create_pending(nominal), cancelled,
            step("pay_order", 409, headers={pay_key: "payment-key"}, equals={"detail": "order_cancelled"}),
            stays_cancelled, step("get_payments", 200, count=0),
        ],
        "pay_pending_order": [create_pending(nominal), pay("payment-key"), paid, payment_evidence],
        "repeat_payment_is_idempotent": [
            create_pending(nominal), pay("payment-key"),
            step("pay_order", 200, headers={pay_key: "payment-key"}, equals={
                "id": {"ref": "paymentId"}, "status": "SUCCEEDED", "order_id": {"ref": "orderId"},
            }),
            step("pay_order", 409, headers={pay_key: "different-key"}, equals={"detail": "order_already_paid"}),
            paid, payment_evidence,
        ],
    }
    for steps in out.values():
        for item in steps:
            response = operations[item["operation"]]["responses"].get(str(item["http"]), {})
            if "schema" not in response.get("content", {}).get("application/json", {}):
                raise ValueError(f"Missing JSON response schema for {item['operation']} {item['http']}")
    return out


def render(contract: dict, cases: dict[str, list[dict]]) -> str:
    environment = Environment(
        loader=FileSystemLoader(Path(__file__).parent), undefined=StrictUndefined,
        keep_trailing_newline=True,
    )
    environment.filters["python_literal"] = pformat
    source = environment.get_template("test_order_api.py.j2").render(
        operations=contract["operations"], schemas=contract["schemas"], cases=cases,
    )
    ast.parse(source)
    return source


def write_artifacts(contract: dict, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    cases = cases_for(contract)
    for name, data in (("operations.json", contract), ("cases.json", cases)):
        (directory / name).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    script = directory / "test_generated_order_api.py"
    script.write_bytes(render(contract, cases).encode("utf-8"))
    return script


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("openapi", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(write_artifacts(load(args.openapi), args.output))
