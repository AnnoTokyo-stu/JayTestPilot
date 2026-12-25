"""Read and validate local OpenAPI 3.0/3.1 JSON or YAML documents."""

import json
from pathlib import Path
from urllib.parse import unquote

import yaml
from openapi_spec_validator import validate

METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def check_references(value: object) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {"$ref", "$dynamicRef"} and (not isinstance(child, str) or not child.startswith("#/")):
                raise ValueError("Only same-document JSON Pointer references are supported")
            check_references(child)
    elif isinstance(value, list):
        for child in value:
            check_references(child)


def resolve(document: dict, item: dict) -> dict:
    seen = set()
    while "$ref" in item:
        ref = item["$ref"]
        if ref in seen:
            raise ValueError(f"Circular reference: {ref}")
        seen.add(ref)
        item = document
        for token in unquote(ref[2:]).split("/"):
            item = item[token.replace("~1", "/").replace("~0", "~")]
    return item


def extract(document: dict) -> dict:
    operations = {}
    for path, raw_entry in document["paths"].items():
        entry = resolve(document, raw_entry)
        for method, operation in entry.items():
            if method not in METHODS:
                continue
            parameters = {}
            for raw_parameter in [*entry.get("parameters", []), *operation.get("parameters", [])]:
                parameter = resolve(document, raw_parameter)
                parameters[(parameter["in"], parameter["name"])] = parameter
            operation_id = operation.get("operationId", f"{method}:{path}")
            operations[operation_id] = {
                "method": method.upper(),
                "path": path,
                "parameters": list(parameters.values()),
                "request_body": resolve(document, operation["requestBody"]) if "requestBody" in operation else None,
                "responses": {
                    str(code): resolve(document, response) for code, response in operation["responses"].items()
                },
                "security": operation.get("security", document.get("security", [])),
            }
    components = document.get("components", {})
    return {
        "openapi": document["openapi"],
        "title": document["info"]["title"],
        "operations": operations,
        "schemas": components.get("schemas", {}),
        "security_schemes": components.get("securitySchemes", {}),
    }


def load(path: Path) -> dict:
    source = path.read_text(encoding="utf-8")
    document = json.loads(source) if path.suffix.lower() == ".json" else yaml.safe_load(source)
    if not isinstance(document, dict) or not str(document.get("openapi", "")).startswith(("3.0.", "3.1.")):
        raise ValueError("Expected an OpenAPI 3.0 or 3.1 document")
    check_references(document)
    validate(document)
    return extract(document)
