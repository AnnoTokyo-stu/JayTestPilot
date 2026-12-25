"""Validate a sequential API draft and compile its self-contained test artifact."""

import ast
import hashlib
import json
import re
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.errors import ValidationFailed
from app.flow_contract import FlowOut, IrStep, IrValue, TestIR
from app.models import ApiDependency, ApiOperation, ApiSpec, Environment
from app.openapi_import import _resolve
from app.security.secrets import redact, reject_plaintext_in_variables

JSON_TYPES = {
    str: "string",
    int: "integer",
    float: "number",
    bool: "boolean",
    dict: "object",
    list: "array",
    type(None): "null",
}
SCRIPT_TEMPLATE = Path(__file__).with_name("api_flow_test.py.tmpl")


def canonical(value) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False
    )


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _schema(document, value):
    return _resolve(document, value) if isinstance(value, dict) else {}


def _json_schema(document, message):
    if not message:
        return {}
    if "schema" in message:
        return _schema(document, message["schema"])
    for media, content in message.get("content", {}).items():
        if media == "application/json" or media.endswith("+json"):
            return _schema(document, content.get("schema"))
    return {}


def _types(schema):
    result = schema.get("type")
    values = set(result if isinstance(result, list) else [result] if result else [])
    if not values and "properties" in schema:
        values.add("object")
    if schema.get("nullable") and values:
        values.add("null")
    if "number" in values:
        values.add("integer")
    return values


def _at_pointer(document, root, pointer):
    for token in pointer.split("/")[1:]:
        key = token.replace("~1", "/").replace("~0", "~")
        if key in root.get("properties", {}):
            root = _schema(document, root["properties"][key])
        elif key.isascii() and key.isdecimal() and "items" in root:
            root = _schema(document, root["items"])
        else:
            raise ValidationFailed("JSON pointer is not declared in the response schema")
    return root


def _check_literal(document, schema, value):
    types = _types(schema)
    if types and JSON_TYPES[type(value)] not in types:
        raise ValidationFailed("input type does not match the API contract", expected=sorted(types))
    if isinstance(value, dict):
        if set(schema.get("required", [])) - value.keys():
            raise ValidationFailed("required JSON body field is missing")
        for key, raw in schema.get("properties", {}).items():
            if key in value:
                _check_literal(document, _schema(document, raw), value[key])
    elif isinstance(value, list) and "items" in schema:
        for item in value:
            _check_literal(document, _schema(document, schema["items"]), item)


def _security_options(operation, document):
    components = document.get("components", {}).get(
        "securitySchemes", document.get("securityDefinitions", {})
    )
    alternatives = []
    for requirement in operation.security:
        targets = set()
        for name in requirement:
            scheme = _schema(document, components.get(name))
            if scheme.get("type") == "http" and scheme.get("scheme", "").lower() == "bearer":
                targets.add("header.Authorization")
            elif scheme.get("type") == "apiKey" and scheme.get("in") in ("header", "query"):
                targets.add(f"{scheme['in']}.{scheme['name']}")
            else:
                break
        else:
            alternatives.append(targets)
    return alternatives


def validate_draft_values(operation, document, step):
    auth = set().union(*_security_options(operation, document))
    for target, binding in step.inputs.items():
        if binding.source == "literal" and (
            target in auth
            or redact({target: None})[target] is not None
            or redact(binding.value) != binding.value
        ):
            raise ValidationFailed(
                "sensitive inputs require references", step=step.key, target=target
            )
    for assertion in step.assertions:
        if (
            redact({assertion.pointer: None})[assertion.pointer] is not None
            or redact(assertion.equals) != assertion.equals
        ):
            raise ValidationFailed(
                "assertion values cannot contain sensitive fields", step=step.key
            )


def _step_value(session, operation, ref, prior, target):
    if ref.step not in prior:
        raise ValidationFailed("step reference must target an earlier step")
    previous, document, response_schema = prior[ref.step]
    edge = session.get(ApiDependency, ref.dependency_id)
    if (
        edge is None
        or edge.project_id != operation.project_id
        or edge.status != "CONFIRMED"
        or edge.source_endpoint_id != previous.id
        or edge.target_endpoint_id != operation.id
    ):
        raise ValidationFailed(
            "step mapping requires a confirmed dependency between the exact operation versions"
        )
    source_expression = f"$response.body#{ref.pointer}"
    key = target.removeprefix("body.") if target.startswith("body.") else target.partition(".")[2]
    mapping = edge.mapping.get("parameters", {}) if edge.source == "OPENAPI" else edge.mapping
    expected = (
        edge.mapping.get("request_body")
        if target == "body" and edge.source == "OPENAPI"
        else mapping.get(target, mapping.get(key))
    )
    if expected != source_expression:
        raise ValidationFailed("step mapping differs from the confirmed dependency")
    return IrValue(
        source="step", step=ref.step, pointer=ref.pointer, dependency_id=edge.id, scheme=ref.scheme
    ), _types(_at_pointer(document, response_schema, ref.pointer))


def _compile_inputs(session, operation, document, step, prior, flow, environment):
    targets = {
        f"{p['in']}.{p['name']}": _schema(document, p.get("schema", p))
        for p in operation.parameters
        if p["in"] != "body"
    }
    required = {
        f"{p['in']}.{p['name']}"
        for p in operation.parameters
        if p.get("required") and p["in"] in {"path", "query", "header"}
    }
    alternatives = _security_options(operation, document)
    if operation.security and not any(targets <= step.inputs.keys() for targets in alternatives):
        raise ValidationFailed("supported authentication inputs are missing")
    auth = set().union(*alternatives)
    targets.update({name: {"type": "string"} for name in auth})
    body = _json_schema(document, operation.request_body)
    body_fields = {k for k in step.inputs if k.startswith("body.")}
    if "body" in step.inputs and body_fields:
        raise ValidationFailed("whole body and body field mappings are mutually exclusive")
    if operation.request_body is not None:
        if not body:
            raise ValidationFailed("only JSON request bodies are supported")
        targets["body"] = body
        targets.update(
            {
                f"body.{name}": _schema(document, schema)
                for name, schema in body.get("properties", {}).items()
            }
        )
        if "body" not in step.inputs:
            if operation.request_body.get("required") and not body_fields:
                required.add("body")
            if body_fields or operation.request_body.get("required"):
                required.update(f"body.{name}" for name in body.get("required", []))
    if missing := sorted(required - step.inputs.keys()):
        raise ValidationFailed("required operation inputs are missing", inputs=missing)

    compiled = {}
    for target, ref in step.inputs.items():
        if target not in targets or target.startswith("cookie."):
            raise ValidationFailed("input is not declared by the operation", target=target)
        sensitive = target in auth or redact({target: None})[target] is not None
        if sensitive and ref.source not in ("secret", "step"):
            raise ValidationFailed("sensitive input must use a controlled reference", target=target)
        if ref.source == "step":
            item, source_types = _step_value(session, operation, ref, prior, target)
            wanted = _types(targets[target])
            if wanted and (not source_types or not source_types <= wanted):
                raise ValidationFailed(
                    "response field type is incompatible with the input", target=target
                )
            if ref.scheme == "bearer" and (
                not target.startswith("header.") or source_types != {"string"}
            ):
                raise ValidationFailed(
                    "bearer mappings require a string response field and a header", target=target
                )
        elif ref.source == "secret":
            reference = environment.secret_refs.get(ref.name, "")
            if not reference.startswith("env:") or not target.startswith(("header.", "query.")):
                raise ValidationFailed(
                    "input requires a configured environment Secret reference", target=target
                )
            if _types(targets[target]) - {"string"}:
                raise ValidationFailed("Secret references require a string input", target=target)
            item = IrValue(source="secret", ref=reference, scheme=ref.scheme)
        else:
            value = ref.value if ref.source == "literal" else _named_value(ref, flow, environment)
            if redact(value) != value:
                raise ValidationFailed("input contains a sensitive field", target=target)
            _check_literal(document, targets[target], value)
            item = IrValue(source="literal", value=value)
        compiled[target] = item
    return compiled


def _named_value(ref, flow, environment):
    values = flow.fixtures if ref.source == "fixture" else environment.variables
    if ref.name not in values:
        raise ValidationFailed("input refers to an undefined fixture or environment variable")
    return values[ref.name]


def compile_flow(session: Session, flow, environment: Environment, *, fixture_values=None) -> TestIR:
    draft = FlowOut.model_validate(flow)
    if fixture_values:
        draft.fixtures = draft.fixtures | fixture_values
    reject_plaintext_in_variables(draft.fixtures)
    prior = {}
    steps = []
    for step in draft.steps:
        try:
            operation = session.get(ApiOperation, step.operation_id)
            if operation is None or operation.project_id != flow.project_id:
                raise ValidationFailed("operation version is unavailable in this project")
            if (
                not operation.path.startswith("/")
                or operation.path.startswith("//")
                or re.search(r"[\\?#\r\n]", operation.path)
            ):
                raise ValidationFailed("operation must use a relative HTTP path")
            document = session.get(ApiSpec, operation.api_spec_id).document
            status = str(step.expected_status)
            response = (
                operation.responses.get(status)
                or operation.responses.get(f"{status[0]}XX")
                or operation.responses.get("default")
            )
            if response is None:
                raise ValidationFailed("expected status is not declared by the operation")
            response_schema = _json_schema(document, response)
            inputs = _compile_inputs(session, operation, document, step, prior, draft, environment)
            for assertion in step.assertions:
                if (
                    not response_schema
                    or redact(assertion.equals) != assertion.equals
                    or redact({assertion.pointer: None})[assertion.pointer] is not None
                ):
                    raise ValidationFailed(
                        "assertions require a declared JSON response and non-sensitive values"
                    )
                _check_literal(
                    document,
                    _at_pointer(document, response_schema, assertion.pointer),
                    assertion.equals,
                )
            steps.append(
                IrStep(
                    key=step.key,
                    operation_id=operation.id,
                    api_spec_id=operation.api_spec_id,
                    method=operation.method,
                    path=operation.path,
                    inputs=inputs,
                    expected_status=step.expected_status,
                    assertions=step.assertions,
                    timeout_seconds=step.timeout_seconds,
                )
            )
            prior[step.key] = (operation, document, response_schema)
        except ValidationFailed as exc:
            raise ValidationFailed(exc.message, step=step.key, **exc.details) from exc
    return TestIR(
        project_id=flow.project_id,
        flow_id=flow.id,
        flow_revision=flow.revision,
        environment_id=environment.id,
        environment_version=environment.version,
        base_url=environment.base_url.rstrip("/"),
        steps=steps,
    )


def render_script(ir: TestIR) -> str:
    payload = canonical(ir.model_dump(mode="json"))
    script = SCRIPT_TEMPLATE.read_text(encoding="utf-8").replace("__TEST_IR__", repr(payload), 1)
    ast.parse(script)
    return script
