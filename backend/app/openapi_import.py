"""Offline parsing for uploaded OpenAPI and Swagger documents."""

import json
from urllib.parse import unquote

import yaml
from openapi_spec_validator import (
    OpenAPIV2SpecValidator,
    OpenAPIV30SpecValidator,
    OpenAPIV31SpecValidator,
)
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError

from app.core.errors import ValidationFailed

MAX_DOCUMENT_CHARS = 512_000
METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


class OfflineV2(OpenAPIV2SpecValidator):
    resolver_handlers = {}


class OfflineV30(OpenAPIV30SpecValidator):
    resolver_handlers = {}


class OfflineV31(OpenAPIV31SpecValidator):
    resolver_handlers = {}


def _normalize(value: object) -> dict:
    """Limit expanded YAML structure and normalize numeric response keys to strings."""
    remaining = 40_000
    text_budget = MAX_DOCUMENT_CHARS

    def visit(node, depth):
        nonlocal remaining, text_budget
        remaining -= 1
        if remaining < 0 or depth > 80:
            raise ValidationFailed("contract structure exceeds import limits")
        if isinstance(node, dict):
            result = {}
            for key, child in node.items():
                if type(key) not in (str, int) or "\x00" in str(key) or str(key) in result:
                    raise ValidationFailed("invalid contract mapping key")
                text_budget -= len(str(key))
                if text_budget < 0:
                    raise ValidationFailed("expanded contract exceeds the import size limit")
                result[str(key)] = visit(child, depth + 1)
            return result
        if isinstance(node, list):
            return [visit(child, depth + 1) for child in node]
        if isinstance(node, str):
            text_budget -= len(node)
            if text_budget < 0:
                raise ValidationFailed("expanded contract exceeds the import size limit")
            if "\x00" in node:
                raise ValidationFailed("contract contains an invalid character")
        return node

    if not isinstance(value, dict):
        raise ValidationFailed("contract must be an object")
    return visit(value, 0)


def _pointer(document: dict, ref: str):
    if not isinstance(ref, str) or not ref.startswith("#/"):
        raise ValidationFailed("only document-local JSON Pointer references are supported")
    value = document
    try:
        for part in unquote(ref[2:]).split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            if isinstance(value, dict):
                value = value[key]
            elif isinstance(value, list) and key.isascii() and key.isdecimal():
                value = value[int(key)]
            else:
                raise KeyError(key)
    except (KeyError, IndexError, ValueError) as exc:
        raise ValidationFailed("unresolved document-local reference") from exc
    return value


def _check_references(document: dict) -> None:
    pending = [document]
    while pending:
        item = pending.pop()
        if isinstance(item, dict):
            for key, value in item.items():
                if key in {"$ref", "$dynamicRef", "$recursiveRef", "operationRef"}:
                    _pointer(document, value)
                if isinstance(value, (dict, list)):
                    pending.append(value)
        elif isinstance(item, list):
            pending.extend(child for child in item if isinstance(child, (dict, list)))


def _resolve(document: dict, value: dict) -> dict:
    visited = set()
    while isinstance(value, dict) and "$ref" in value:
        ref = value["$ref"]
        if ref in visited:
            raise ValidationFailed("circular reference to an operation object")
        visited.add(ref)
        value = _pointer(document, ref)
    if not isinstance(value, dict):
        raise ValidationFailed("contract reference does not identify an object")
    return value


def parse(text: str, file_format: str) -> tuple[dict, str, str]:
    if len(text) > MAX_DOCUMENT_CHARS:
        raise ValidationFailed("contract exceeds the import size limit")
    try:
        document = _normalize(json.loads(text) if file_format == "json" else yaml.safe_load(text))
        canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False)
        if len(canonical) > MAX_DOCUMENT_CHARS:
            raise ValidationFailed("expanded contract exceeds the import size limit")
        version = str(document.get("openapi", document.get("swagger", "")))
        validators = {"2.0": OfflineV2, "3.0": OfflineV30, "3.1": OfflineV31}
        validator = validators.get(".".join(version.split(".")[:2]))
        if validator is None:
            raise ValidationFailed("expected Swagger 2.0 or OpenAPI 3.0/3.1")
        _check_references(document)
        if not validator(document).is_valid():
            raise ValidationFailed("invalid OpenAPI contract")
    except (ValueError, TypeError, yaml.YAMLError, OpenAPIValidationError, RecursionError) as exc:
        raise ValidationFailed("invalid OpenAPI contract") from exc
    return document, canonical, version


def operations(document: dict) -> list[dict]:
    rows = []
    for path, raw_entry in document.get("paths", {}).items():
        entry = _resolve(document, raw_entry)
        for method, operation in entry.items():
            if method not in METHODS:
                continue
            operation = _resolve(document, operation)
            parameters = {}
            for raw in [*entry.get("parameters", []), *operation.get("parameters", [])]:
                parameter = _resolve(document, raw)
                parameters[(parameter["in"], parameter["name"])] = parameter
            body = operation.get("requestBody")
            if document.get("swagger") == "2.0":
                body = next((value for (kind, _), value in parameters.items() if kind == "body"), None)
            rows.append(
                {
                    "operation_id": operation.get("operationId") or f"{method.upper()} {path}",
                    "method": method.upper(),
                    "path": path,
                    "summary": operation.get("summary"),
                    "parameters": list(parameters.values()),
                    "request_body": _resolve(document, body) if body is not None else None,
                    "responses": {
                        status: _resolve(document, response)
                        for status, response in operation["responses"].items()
                    },
                    "security": operation.get("security", document.get("security", [])),
                }
            )
    if len({row["operation_id"] for row in rows}) != len(rows):
        raise ValidationFailed("operation IDs must be unique within a contract")
    return rows


def linked_operations(document: dict, rows: list[dict]):
    by_id = {row["operation_id"]: row for row in rows}
    by_path = {(row["path"], row["method"].lower()): row for row in rows}
    for row in rows:
        for status, response in row["responses"].items():
            for name, raw in response.get("links", {}).items():
                link = _resolve(document, raw)
                if "operationId" in link:
                    target = by_id.get(link["operationId"])
                else:
                    path = unquote(link["operationRef"][2:]).split("/")
                    target = None
                    if len(path) == 3 and path[0] == "paths":
                        target = by_path.get(
                            (path[1].replace("~1", "/").replace("~0", "~"), path[2])
                        )
                if target is None:
                    raise ValidationFailed("OpenAPI link does not identify an imported operation")
                mapping = {"parameters": link.get("parameters", {})}
                if "requestBody" in link:
                    mapping["request_body"] = link["requestBody"]
                yield row["operation_id"], target["operation_id"], f"{status}:{name}", mapping
