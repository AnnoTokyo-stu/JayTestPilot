"""P1-03 catalog acceptance against the local PostgreSQL and order fixture."""

import json
from copy import deepcopy

import httpx
import yaml

from app.mcp.tools import (
    tool_get_api_dependency_graph,
    tool_import_openapi,
    tool_propose_api_dependency,
)
from tests.conftest import sut_a_url


def _project(client, unique):
    response = client.post("/api/v1/projects", json={"name": unique("catalog")})
    assert response.status_code == 201
    return response.json()["id"]


def _upload(project_id, document, *, source="items", format="json"):
    return {
        "project_id": project_id,
        "source": source,
        "format": format,
        "content": yaml.safe_dump(document) if format == "yaml" else json.dumps(document),
    }


def _specification():
    return {
        "openapi": "3.1.0",
        "info": {"title": "Item catalog", "version": "1.0"},
        "components": {
            "schemas": {"Item": {"type": "object", "properties": {"id": {"type": "integer"}}}},
            "securitySchemes": {"bearer": {"type": "http", "scheme": "bearer"}},
            "responses": {
                "Item": {
                    "description": "An item",
                    "content": {
                        "application/json": {"schema": {"$ref": "#/components/schemas/Item"}},
                    },
                }
            },
        },
        "security": [{"bearer": []}],
        "paths": {
            "/items": {
                "post": {
                    "operationId": "createItem",
                    "requestBody": {
                        "content": {
                            "application/json": {"schema": {"$ref": "#/components/schemas/Item"}},
                        }
                    },
                    "responses": {
                        "201": {
                            "description": "Created",
                            "links": {
                                "find": {
                                    "operationRef": "#/paths/~1items~1{id}/get",
                                    "parameters": {"id": "$response.body#/id"},
                                },
                            },
                        }
                    },
                }
            },
            "/items/{id}": {
                "parameters": [
                    {"name": "id", "in": "path", "required": True, "schema": {"type": "integer"}},
                ],
                "get": {
                    "operationId": "getItem",
                    "security": [],
                    "responses": {"200": {"$ref": "#/components/responses/Item"}},
                },
            },
        },
    }


def _graph(client, project_id):
    response = client.get("/api/v1/api-dependencies/graph", params={"project_id": project_id})
    assert response.status_code == 200
    return response.json()


def test_order_json_yaml_replay_preserves_single_asset_version(client, unique):
    project = _project(client, unique)
    response = httpx.get(f"{sut_a_url()}/openapi.json", trust_env=False)
    response.raise_for_status()
    document = response.json()
    first = client.post("/api/v1/api-specs", json=_upload(project, document, source="orders"))
    again = client.post(
        "/api/v1/api-specs", json=_upload(project, document, source="orders", format="yaml")
    )
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json() == first.json()
    params = {"project_id": project, "api_spec_id": first.json()["id"]}
    operations = client.get("/api/v1/api-endpoints", params=params).json()
    assert {item["operation_id"] for item in operations} == {
        "login", "create_order", "get_order", "cancel_order", "pay_order", "get_payments",
    }
    assert any(operation["method"] == "POST" for operation in operations)
    assert client.get("/api/v1/api-specs", params={"project_id": project}).json()["total"] == 1


def test_second_contract_links_and_revision_history_are_shared_by_mcp_and_rest(client, unique):
    project = _project(client, unique)
    document = _specification()
    # Unquoted response keys are valid YAML input and normalize to JSON strings.
    yaml_document = deepcopy(document)
    response_object = yaml_document["paths"]["/items"]["post"]["responses"]
    response_object[201] = response_object.pop("201")
    imported = tool_import_openapi(**_upload(project, yaml_document, format="yaml"))["spec"]
    replay = client.post("/api/v1/api-specs", json=_upload(project, document))
    assert replay.status_code == 200
    assert replay.json()["id"] == imported["id"]
    operations = client.get(
        "/api/v1/api-endpoints",
        params={
            "project_id": project,
            "api_spec_id": imported["id"],
        },
    ).json()
    create, read = operations
    assert create["security"] == [{"bearer": []}]
    assert create["request_body"]["content"]["application/json"]["schema"]["$ref"].endswith("/Item")
    assert read["parameters"][0]["schema"]["type"] == "integer"
    assert read["responses"]["200"]["description"] == "An item" and read["security"] == []
    graph = _graph(client, project)
    assert graph == tool_get_api_dependency_graph(project)
    (edge,) = graph["edges"]
    assert (edge["source"], edge["status"], edge["source_ref"]) == (
        "OPENAPI",
        "PROPOSED",
        "201:find",
    )
    assert edge["mapping"] == {"parameters": {"id": "$response.body#/id"}}
    document["info"]["version"] = "2.0"
    version = client.post("/api/v1/api-specs", json=_upload(project, document))
    assert version.status_code == 201 and version.json()["revision"] == 2
    edges = _graph(client, project)["edges"]
    by_id = {item["id"]: item for item in edges}
    assert by_id.pop(edge["id"]) == edge
    (new_edge,) = by_id.values()
    assert new_edge["source_endpoint_id"] != edge["source_endpoint_id"]
    assert new_edge["status"] == "PROPOSED"


def test_invalid_contracts_do_not_create_assets(client, unique):
    project = _project(client, unique)
    for ref in ("#/components/responses/Unknown", "https://example.invalid/openapi.json"):
        document = _specification()
        document["paths"]["/items/{id}"]["get"]["responses"]["200"]["$ref"] = ref
        result = client.post("/api/v1/api-specs", json=_upload(project, document))
        assert result.status_code == 400 and result.json()["error"]["code"] == "VALIDATION_ERROR"
    malformed = _upload(project, _specification()) | {"content": "{"}
    assert client.post("/api/v1/api-specs", json=malformed).status_code == 400
    assert client.get("/api/v1/api-specs", params={"project_id": project}).json()["total"] == 0
    assert _graph(client, project) == {"nodes": [], "edges": []}


def test_review_preserves_provenance_rejects_cycles_and_scopes_writes(client, unique):
    project = _project(client, unique)
    other = _project(client, unique)
    result = client.post("/api/v1/api-specs", json=_upload(project, _specification()))
    assert result.status_code == 201
    (edge,) = _graph(client, project)["edges"]
    proposal = {
        "project_id": project,
        "source_endpoint_id": edge["target_endpoint_id"],
        "target_endpoint_id": edge["source_endpoint_id"],
        "mapping": {"id": "itemId"},
    }
    denied = client.post("/api/v1/api-dependencies", json=proposal | {"project_id": other})
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "PROJECT_SCOPE_MISMATCH"
    first = tool_propose_api_dependency(**proposal)
    assert first["created"] and first["dependency"]["source"] == "AI_SUGGESTED"
    assert tool_propose_api_dependency(**proposal) == {**first, "created": False}
    review = f"/api/v1/api-dependencies/{edge['id']}/review"
    denied = client.post(review, params={"project_id": other}, json={"decision": "CONFIRMED"})
    assert denied.status_code == 403 and edge in _graph(client, project)["edges"]
    good = client.post(review, params={"project_id": project}, json={"decision": "CONFIRMED"})
    assert good.status_code == 200 and good.json()["reviewed_by"] == "local-operator"
    reverse = f"/api/v1/api-dependencies/{first['dependency']['id']}/review"
    blocked = client.post(reverse, params={"project_id": project}, json={"decision": "CONFIRMED"})
    assert blocked.status_code == 409
    rejected = client.post(
        reverse, params={"project_id": project}, json={"decision": "REJECTED", "note": "cycle"}
    )
    assert rejected.status_code == 200 and rejected.json()["review_note"] == "cycle"
    assert {d["id"]: d["status"] for d in _graph(client, project)["edges"]} == {
        edge["id"]: "CONFIRMED",
        first["dependency"]["id"]: "REJECTED",
    }


def test_swagger_body_parameter_and_auth_are_kept(client, unique):
    project = _project(client, unique)
    doc = {
        "swagger": "2.0",
        "info": {"title": "Legacy fixture", "version": "1"},
        "securityDefinitions": {"header": {"type": "apiKey", "name": "X-Fake-Key", "in": "header"}},
        "security": [{"header": []}],
        "paths": {
            "/items": {
                "post": {
                    "parameters": [
                        {"name": "item", "in": "body", "schema": {"type": "object"}},
                    ],
                    "responses": {"201": {"description": "Created"}},
                }
            }
        },
    }
    response = client.post("/api/v1/api-specs", json=_upload(project, doc))
    assert response.status_code == 201 and response.json()["openapi_version"] == "2.0"
    (row,) = client.get(
        "/api/v1/api-endpoints",
        params={
            "project_id": project,
            "api_spec_id": response.json()["id"],
        },
    ).json()
    assert row["request_body"]["schema"] == {"type": "object"}
    assert row["security"] == [{"header": []}]
