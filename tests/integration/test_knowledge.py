"""Acceptance of local retrieval, publication, and the MCP egress boundary."""

import json
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app import knowledge
from app.core.errors import TargetNotAuthorized
from app.db import get_sessionmaker
from app.knowledge_embeddings import EmbeddingUnavailable
from app.mcp.tools import (
    tool_get_api_dependency_graph,
    tool_get_prd_trace,
    tool_get_project_knowledge,
)
from app.models import KnowledgeChunk
from tests.integration.test_web_assets import V1, _expect, _import, _project

ROOT = f"{V1}/knowledge"
pytestmark = pytest.mark.requires_db


def _index(client, project, asset, kind="DOCUMENT", *, code=200):
    return _expect(
        client.post(
            f"{ROOT}/sources",
            json={
                "project_id": project,
                "kind": kind,
                "asset_id": asset,
            },
        ),
        code,
    )


def _review(
    client,
    project,
    item,
    *,
    action="PUBLISH",
    visibility="LOCAL",
    confirm_public=False,
    code=200,
):
    return _expect(
        client.post(
            f"{ROOT}/sources/{item}/review",
            params={"project_id": project},
            json={
                "action": action,
                "visibility": visibility,
                "confirm_public": confirm_public,
            },
        ),
        code,
    )


def _search(client, project, query):
    return _expect(
        client.post(f"{ROOT}/search", json={"project_id": project, "query": query}), 200
    )


def _document(client, project, source, text, format="md"):
    return _import(client, project, source, format, text)


def seed(client, project):
    documents = [
        (
            "订单业务规则",
            (
                "# 订单取消\n需求：订单取消后的交易规则\n"
                "规则：订单已取消时禁止支付，重试被拒绝，支付记录保持为 0。"
            ),
            "md",
        ),
        (
            "购物车 PRD",
            (
                "# 购物车\n需求：搜索商品并加入购物车\n"
                "规则：一次添加一件商品，购物车显示商品名称和数量，数量为 1。"
            ),
            "md",
        ),
        (
            "登录测试规范",
            (
                "错误密码验证\n规则：密码错误时页面显示错误提示，"
                "并保持未登录状态，账户菜单仍有登录入口。"
            ),
            "txt",
        ),
    ]
    for title, text, form in documents:
        doc = _document(client, project, title, text, form)
        indexed = _index(client, project, doc["id"])
        assert indexed["index_status"] == "READY", indexed["index_error"]
        _review(
            client, project, indexed["id"], visibility="PUBLIC", confirm_public=True
        )
    spec = {
        "openapi": "3.1.0",
        "info": {"title": "合成订单接口", "version": "1.0"},
        "paths": {
            "/orders/{orderId}/pay": {
                "post": {
                    "operationId": "pay_order",
                    "summary": "为订单支付",
                    "parameters": [
                        {
                            "in": "path",
                            "name": "orderId",
                            "required": True,
                            "schema": {"type": "string"},
                        }
                    ],
                    "responses": {
                        "200": {"description": "支付成功"},
                        "409": {"description": "已取消订单拒绝支付"},
                    },
                }
            }
        },
    }
    asset = _expect(
        client.post(
            f"{V1}/api-specs",
            json={
                "project_id": project,
                "source": "订单接口",
                "format": "json",
                "content": json.dumps(spec),
            },
        ),
        201,
    )
    indexed = _index(client, project, asset["id"], "OPENAPI")
    assert indexed["index_status"] == "READY", indexed
    _review(client, project, indexed["id"], visibility="PUBLIC", confirm_public=True)
    return asset["id"]


def test_fixed_retrieval_and_citations(live_api, unique):
    project = _project(live_api, unique)
    asset = seed(live_api, project)
    question_file = (
        Path(__file__).resolve().parents[2] / "benchmarks/knowledge_queries.json"
    )
    examples = json.loads(question_file.read_text(encoding="utf-8"))
    for example in examples:
        result = _search(live_api, project, example["query"])
        if "source" not in example:
            assert result == {
                "status": "NO_EVIDENCE",
                "message": "未找到依据",
                "items": [],
            }, result
            continue
        match = next(
            (
                item
                for item in result["items"]
                if item["source"] == example["source"]
                and example["contains"] in item["excerpt"]
            ),
            None,
        )
        assert match is not None, (example["id"], result)
        assert match["revision"] == 1
        assert match["location"].startswith(("line:", "/paths/"))
        cloud = tool_get_project_knowledge(project_id=project, query=example["query"])
        assert cloud == result
    assert all(
        node["api_spec_id"] != asset
        for node in tool_get_api_dependency_graph(project)["nodes"]
    )
    assert (
        _expect(
            live_api.get(f"{V1}/api-specs/{asset}", params={"project_id": project}), 200
        )["id"]
        == asset
    )


def test_version_isolation_withdrawal_and_index_retry(client, unique, monkeypatch):
    project, other = _project(client, unique), _project(client, unique)
    title = "取消订单的支付规则"
    old = _document(
        client, project, title, "规则：订单取消后禁止付款，支付记录保持为零。"
    )
    new = _document(
        client, project, title, "规则：订单取消后禁止付款，状态必须显示取消。"
    )
    unrelated = _document(client, other, title, "规则：订单取消后允许线下付款。")
    _index(client, project, unrelated["id"], code=403)
    first = _index(client, project, old["id"])
    assert first["index_status"] == "READY", first
    assert _index(client, project, old["id"]) == first
    with get_sessionmaker()() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(KnowledgeChunk)
                .where(KnowledgeChunk.source_id == first["id"])
            )
            == first["chunk_count"]
            > 0
        )
    _review(client, project, first["id"], visibility="PUBLIC", code=400)
    _review(client, project, first["id"], visibility="PUBLIC", confirm_public=True)
    query = "取消订单后能付款吗"
    assert _search(client, project, query)["items"][0]["asset_id"] == old["id"]

    def fail(*_, **__):
        raise EmbeddingUnavailable("验收注入的向量故障")

    with monkeypatch.context() as patch:
        patch.setattr(knowledge, "vectors", fail)
        failed = _index(client, project, new["id"])
        assert failed["index_status"] == "FAILED"
        assert failed["index_error"] == "验收注入的向量故障"
    _review(client, project, failed["id"], code=409)
    assert _search(client, project, query)["items"][0]["asset_id"] == old["id"]
    second = _index(client, project, new["id"])
    assert second["id"] == failed["id"] and second["index_status"] == "READY"
    assert _search(client, project, query)["items"][0]["asset_id"] == old["id"]
    _review(client, project, second["id"])
    assert _search(client, project, query)["items"][0]["asset_id"] == new["id"]
    assert (
        tool_get_project_knowledge(project_id=project, query=query)["status"]
        == "NO_EVIDENCE"
    )
    with pytest.raises(TargetNotAuthorized):
        tool_get_prd_trace(project, new["id"])
    for version in (first, second):
        url = f"{ROOT}/sources/{version['id']}"
        _expect(client.get(url, params={"project_id": other}), 403)
        detail = _expect(client.get(url, params={"project_id": project}), 200)
        assert detail["chunks"][0]["location"] == "line:1"
    assert (
        _expect(
            client.get(f"{V1}/documents/{old['id']}", params={"project_id": project}),
            200,
        )["revision"]
        == 1
    )
    other_item = _index(client, other, unrelated["id"])
    _review(client, other, other_item["id"], visibility="PUBLIC", confirm_public=True)
    assert _search(client, other, query)["items"][0]["asset_id"] == unrelated["id"]
    _review(client, project, second["id"], action="WITHDRAW")
    assert _search(client, project, query)["status"] == "NO_EVIDENCE"
    _review(client, project, first["id"], code=409)


def test_public_confirmation_rejects_secret_and_returns_no_excerpt(client, unique):
    project = _project(client, unique)
    doc = _document(
        client,
        project,
        "内部合成材料",
        "回调服务测试说明\napi_key: synthetic-test-value",
    )
    source = _index(client, project, doc["id"])
    _review(
        client,
        project,
        source["id"],
        visibility="PUBLIC",
        confirm_public=True,
        code=400,
    )
    _review(client, project, source["id"])
    assert (
        tool_get_project_knowledge(project_id=project, query="回调服务测试")["items"]
        == []
    )
    assert _search(client, project, "回调服务测试")["items"][0]["asset_id"] == doc["id"]
