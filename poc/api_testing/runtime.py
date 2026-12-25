"""Execute generated HTTP steps and retain credential-free failure evidence."""

import json
import os
from pathlib import Path
from urllib.parse import quote, urlsplit

import requests
from jsonschema import Draft202012Validator, FormatChecker, ValidationError
from referencing import Registry

TOKEN_ENV = "JAYTESTPILOT_ORDER_TOKEN"
BASE_URL_ENV = "JAYTESTPILOT_ORDER_URL"
RUN_DIR_ENV = "JAYTESTPILOT_API_RUN_DIR"


def check_fields(actual: dict, expected: dict, variables: dict) -> None:
    for name, value in expected.items():
        if isinstance(value, dict) and "ref" in value:
            value = variables[value["ref"]]
        assert name in actual and actual[name] == value, f"Business assertion failed for '{name}'"


def check_business(payload: object, step: dict, variables: dict) -> None:
    check_fields(payload, step.get("equals", {}), variables)
    if "invalid_field" in step:
        assert any(error["loc"][-1] == step["invalid_field"] for error in payload["detail"]), "Unexpected validation error field"
    if "count" in step:
        assert isinstance(payload, list) and len(payload) == step["count"], "Unexpected payment record count"
    if "first" in step:
        check_fields(payload[0], step["first"], variables)
    for field, variable in step.get("capture", {}).items():
        variables[variable] = payload[field]


def loopback_url(url: str) -> str:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.port is None
        or parsed.username or parsed.password or parsed.path not in ("", "/")
        or parsed.query or parsed.fragment
    ):
        raise ValueError("Order tests require a local IPv4 loopback origin")
    return url.rstrip("/")


def request_step(
    session: requests.Session, origin: str, step: dict, operation: dict,
    schemas: dict, variables: dict, journal: list[dict],
) -> None:
    path = operation["path"]
    assert path.startswith("/") and not path.startswith("//"), "Expected an API-relative path"
    path_values = {name: quote(str(value), safe="") for name, value in variables.items()}
    url = origin + path.format_map(path_values)
    headers = dict(step.get("headers", {}))
    authenticated = step.get("auth", True)
    if authenticated:
        headers["Authorization"] = f"Bearer {os.environ[TOKEN_ENV]}"

    entry = {
        "operation": step["operation"], "method": operation["method"], "path_template": path,
        "request_body_fields": sorted(step.get("body", {})), "bearer_supplied": authenticated,
        "expected_http_status": step["http"],
    }
    journal.append(entry)
    response = session.request(
        operation["method"], url, json=step.get("body"), headers=headers, timeout=4,
        allow_redirects=False,
    )
    entry.update({
        "http_status": response.status_code,
        "seconds": round(response.elapsed.total_seconds(), 4),
        "response_content_type": response.headers.get("Content-Type", "").partition(";")[0],
    })
    assert response.status_code == step["http"], f"Expected HTTP {step['http']}, got {response.status_code}"
    assert entry["response_content_type"] == "application/json", "Expected a JSON response"
    payload = response.json()
    entry["response_json_type"] = type(payload).__name__
    if isinstance(payload, dict):
        entry["response_fields"] = sorted(payload)
        business_status = payload.get("status")
        if business_status in ("PENDING", "CANCELLED", "PAID", "SUCCEEDED"):
            entry["business_status"] = business_status
    if isinstance(payload, list):
        entry["response_count"] = len(payload)
    schema = operation["responses"][str(step["http"])]["content"]["application/json"]["schema"]
    try:
        Draft202012Validator(
            {**schema, "components": {"schemas": schemas}},
            format_checker=FormatChecker(), registry=Registry(),
        ).validate(payload)
    except ValidationError as exc:
        path = ".".join(map(str, exc.absolute_path))
        raise AssertionError(f"Response schema failed at '{path}' ({exc.validator})") from None
    check_business(payload, step, variables)


def run_case(case: str, steps: list[dict], operations: dict, schemas: dict) -> None:
    run_dir = Path(os.environ[RUN_DIR_ENV])
    origin = loopback_url(os.environ[BASE_URL_ENV])
    journal: list[dict] = []
    variables: dict = {}
    try:
        with requests.Session() as session:
            session.trust_env = False
            for step in steps:
                request_step(session, origin, step, operations[step["operation"]], schemas, variables, journal)
    except Exception as exc:
        evidence = run_dir / "failure"
        evidence.mkdir(exist_ok=True)
        (evidence / f"{case}.json").write_text(json.dumps({
            "run_id": run_dir.name, "case": case, "error_type": type(exc).__name__, "exchanges": journal,
        }, indent=2) + "\n", encoding="utf-8")
        raise
