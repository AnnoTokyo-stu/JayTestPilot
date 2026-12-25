"""P1-06 acceptance through document import, human review and real local Chromium."""

import base64
import json
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.mcp.tools import tool_get_page_snapshot, tool_get_prd_trace, tool_get_test_result
from tests.conftest import wait_until
from tests.integration.test_api_runner import _result
from tests.integration.test_flow_preflight import _project

V1 = "/api/v1"
PRD = """# Synthetic shopping
需求：注册用户可搜索并加入商品购物车
规则：单次添加一件商品，购物车显示商品名称和数量
测试点：购物车数量与加购请求一致
角色：注册用户
场景：[CART] 通过商品搜索加入购物车
步骤：登录、搜索 Apple Juice、加入购物车
预期：购物车显示 Apple Juice (1000ml)，数量为 1
数据：{"query":"apple","product":"Apple Juice (1000ml)","quantity":1}
需求：错误密码禁止登录
规则：错误密码显示提示，用户保持未登录
场景：[LOGIN_REJECTED] 用错误密码提交登录
步骤：填写合成账号和错误密码后提交
预期：出现错误提示，停留在登录页，账户菜单仍显示登录入口
数据：{"error":"Invalid email or password."}
需求：取消购物车的结算规则
待确认：PRD 缺少结算规则
"""


def _expect(response, code):
    assert response.status_code == code, response.text
    return response.json()


def _import(client, project, name, fmt, data, *, code=201):
    return _expect(
        client.post(
            f"{V1}/documents",
            json={
                "project_id": project,
                "source": name,
                "format": fmt,
                "content": data,
            },
        ),
        code,
    )


def _pdf():
    output = BytesIO()
    writer = PdfWriter()
    page = writer.add_blank_page(width=200, height=200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        }
    )
    contents = DecodedStreamObject()
    contents.set_data(b"BT /F1 12 Tf 10 100 Td (Synthetic PDF) Tj ET")
    page.replace_contents(contents)
    writer.write(output)
    return output.getvalue()


def _docx():
    output = BytesIO()
    with ZipFile(output, "w") as document:
        document.writestr(
            "word/document.xml",
            """<w:document
          xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:body><w:p><w:r><w:t>Synthetic DOCX</w:t></w:r></w:p></w:body>
          </w:document>""",
        )
    return output.getvalue()


@pytest.mark.requires_db
def test_document_formats_source_and_scope(client, unique):
    project, other = _project(client, unique), _project(client, unique)
    for fmt, raw, location in [
        ("md", b"# Synthetic MD", "line:1"),
        ("txt", b"Synthetic TXT", "line:1"),
        ("pdf", _pdf(), "page:1:line:1"),
        ("docx", _docx(), "paragraph:1"),
    ]:
        content = raw.decode() if fmt in {"md", "txt"} else base64.b64encode(raw).decode()
        doc = _import(client, project, f"synthetic.{fmt}", fmt, content)
        assert doc["segments"][0]["location"] == location
        assert doc["requirements"][0]["source_location"] == location
        assert doc["requirements"][0]["review_status"] == "NEEDS_CONFIRMATION"
        assert doc["sha256"] == sha256(raw).hexdigest()
        original = client.get(
            f"{V1}/documents/{doc['id']}/original", params={"project_id": project}
        )
        assert original.status_code == 200 and original.content == raw
        assert (
            _import(client, project, f"synthetic.{fmt}", fmt, content, code=200)["id"] == doc["id"]
        )
    changed = _import(client, project, "synthetic.md", "md", "# Edited Synthetic MD")
    assert changed["revision"] == 2
    assert (
        client.get(f"{V1}/documents/{changed['id']}", params={"project_id": other}).status_code
        == 403
    )
    assert (
        client.post(
            f"{V1}/documents",
            json={
                "project_id": project,
                "source": "invalid.pdf",
                "format": "pdf",
                "content": "!!!",
            },
        ).status_code
        == 400
    )


def _environment(client, project, *, name="local-web", writes=True):
    return _expect(
        client.post(
            f"{V1}/projects/{project}/environments",
            json={
                "name": name,
                "base_url": "http://ui-sut:3000",
                "allow_dynamic_actions": writes,
            },
        ),
        201,
    )["id"]


def _snapshot(client, project, environment):
    root = f"{V1}/page-snapshots"
    params = {"project_id": project}
    created = _expect(
        client.post(
            root,
            json={
                **params,
                "environment_id": environment,
                "candidates": {
                    "many": {"strategy": "css", "value": "#login-form input"},
                    "nobody": {"strategy": "css", "value": "#never-present"},
                    "semantic_email": {
                    "strategy": "role",
                    "value": "textbox",
                    "name": "Text field for the login email",
                    },
                },
            },
        ),
        202,
    )
    url = f"{root}/{created['id']}"
    assert wait_until(
        lambda: (
            _expect(client.get(url, params=params), 200)["status"]
            in {"SUCCEEDED", "FAILED", "TIMEOUT"}
        ),
        timeout=60,
    )
    result = _expect(client.get(url, params=params), 200)
    if result["status"] != "SUCCEEDED":
        calls = []
        if result["run_ids"]:
            run_url = f"{V1}/test-runs/{result['run_ids'][-1]}"
            run = _expect(client.get(run_url, params=params), 200)
            for attachment in run["attachments"]:
                if attachment["kind"] != "PLAYWRIGHT_TRACE":
                    continue
                data = client.get(f"{run_url}/attachments/{attachment['id']}", params=params)
                with ZipFile(BytesIO(data.content)) as trace:
                    for name in trace.namelist():
                        for line in trace.read(name).splitlines():
                            event = json.loads(line)
                            if event["type"] == "before":
                                calls.append(event.get("apiName") or event.get("method"))
        pytest.fail(f"Snapshot {result['status']}: {result['reason_code']}, trace calls {calls[-12:]}")
    return result


def _case_review(client, params, case, decision, code=200):
    return _expect(
        client.post(
            f"{V1}/test-case-versions/{case['id']}/review",
            params=params,
            json={"decision": decision},
        ),
        code,
    )


def _make_script(client, project, page, case, *, targets=None, code=201):
    return _expect(
        client.post(
            f"{V1}/web-scripts",
            json={
                "project_id": project,
                "page_snapshot_id": page["id"],
                "case_version_id": case["id"],
                "locator_targets": targets or {},
            },
        ),
        code,
    )


def _review_script(client, params, script, *, digest=None, decision="APPROVE", code=200):
    return _expect(
        client.post(
            f"{V1}/web-scripts/{script['id']}/review",
            params=params,
            json={"decision": decision, "digest": digest or script["digest"]},
        ),
        code,
    )


def _submit(client, params, script, key, code=202):
    return _expect(
        client.post(
            f"{V1}/web-scripts/{script['id']}/runs",
            params=params,
            json={"digest": script["digest"]},
            headers={"Idempotency-Key": key},
        ),
        code,
    )


@pytest.mark.requires_db
@pytest.mark.requires_worker
def test_live_web_reviewed_journeys_trace_to_prd_and_keep_failed_evidence(live_api, unique):
    client = live_api
    project, other = _project(client, unique), _project(client, unique)
    params = {"project_id": project}
    env = _environment(client, project)
    doc = _import(client, project, "shopping.md", "md", PRD)
    requirements = doc["requirements"]
    cart_case, wrong_password, missing = (requirement["cases"][0] for requirement in requirements)
    assert requirements[0]["rules"][0]["location"] == "line:3"
    assert requirements[0]["test_points"][0]["location"] == "line:4"
    assert requirements[2]["unresolved"] and missing["review_status"] == "DRAFT"
    assert (
        _case_review(client, params, missing, "APPROVED", 400)["error"]["code"]
        == "VALIDATION_ERROR"
    )
    assert _case_review(client, params, missing, "REJECTED")["review_status"] == "REJECTED"
    assert (
        client.get(
            f"{V1}/test-case-versions/{cart_case['id']}", params={"project_id": other}
        ).status_code
        == 403
    )
    assert tool_get_prd_trace(project, doc["id"])["requirements"][0]["id"] == requirements[0]["id"]

    page = _snapshot(client, project, env)
    counts = page["detail"]["candidates"]
    assert all(counts[key]["verified"] for key in ("email", "password", "submit"))
    assert counts["many"]["count"] > 1 and not counts["many"]["verified"]
    assert counts["nobody"]["count"] == 0 and not counts["nobody"]["verified"]
    assert tool_get_page_snapshot(project, page["id"])["detail"] == page["detail"]
    assert (
        client.get(f"{V1}/page-snapshots/{page['id']}", params={"project_id": other}).status_code
        == 403
    )
    _make_script(client, project, page, cart_case, code=409)
    _case_review(client, params, cart_case, "APPROVED")
    _case_review(client, params, wrong_password, "APPROVED")
    for binding in ("many", "nobody", "password"):
        _make_script(client, project, page, cart_case, targets={"email": binding}, code=400)

    retired = _make_script(client, project, page, cart_case)
    assert _review_script(client, params, retired)["approval_status"] == "APPROVED"
    assert counts["semantic_email"]["verified"]
    script = _make_script(client, project, page, cart_case, targets={"email": "semantic_email"})
    content = client.get(f"{V1}/web-scripts/{script['id']}/script", params=params)
    assert sha256(content.content).hexdigest() == script["script_sha256"]
    _submit(client, params, retired, "stale-script", code=409)
    _review_script(client, params, script, digest=retired["digest"], code=409)
    _submit(client, params, script, "cart", code=409)
    assert _review_script(client, params, script)["approval_status"] == "APPROVED"
    task = _submit(client, params, script, "cart")
    assert _submit(client, params, script, "cart", code=200)["task_id"] == task["task_id"]
    assert (
        client.post(
            f"{V1}/web-scripts/{script['id']}/runs",
            params={"project_id": other},
            json={"digest": script["digest"]},
            headers={"Idempotency-Key": "outside"},
        ).status_code
        == 403
    )
    cart_run = _result(client, task["task_id"], project, "SUCCEEDED")
    assert cart_run["document_id"] == doc["id"]
    assert cart_run["requirement_id"] == requirements[0]["id"]
    assert cart_run["case_version_id"] == cart_case["id"]
    assert cart_run["page_snapshot_id"] == page["id"]
    assert cart_run["approval_digest"] == script["digest"]
    assert cart_run["script_sha256"] == script["script_sha256"]
    assert cart_run["cleanup_status"] == "CLEANED"
    assert cart_run["steps"][-1]["key"] == "cart" and cart_run["steps"][-1]["status"] == "PASSED"

    rejected_script = _make_script(client, project, page, wrong_password)
    _review_script(client, params, rejected_script, decision="REJECT")
    _submit(client, params, rejected_script, "password-blocked", code=409)
    wrong_script = _make_script(client, project, page, wrong_password)
    _review_script(client, params, wrong_script)
    wrong_task = _submit(client, params, wrong_script, "wrong-password")
    rejection = _result(client, wrong_task["task_id"], project, "SUCCEEDED")
    assert rejection["steps"][-1]["key"] == "rejected"

    edited = _expect(
        client.patch(
            f"{V1}/test-case-versions/{cart_case['id']}",
            params=params,
            json={
                "title": cart_case["title"],
                "scenario": "CART",
                "steps": cart_case["steps"],
                "expected": "故意要求购物车数量为 2",
                "data": {**cart_case["data"], "quantity": 2},
            },
        ),
        201,
    )
    assert edited["revision"] == 2 and edited["id"] != cart_case["id"]
    _review_script(client, params, script, code=409)
    _case_review(client, params, edited, "APPROVED")
    faulty = _make_script(client, project, page, edited)
    _review_script(client, params, faulty)
    failure_task = _submit(client, params, faulty, "wrong-quantity")
    failure = _result(client, failure_task["task_id"], project, "FAILED")
    assert failure["case_version_id"] == edited["id"]
    assert failure["reason_code"] == "UI_ASSERTION_FAILED"
    assert failure["evidence_status"] == "COMPLETE", failure
    assert failure["steps"][-1]["key"] == "cart" and failure["steps"][-1]["status"] == "FAILED"
    attachments = {}
    for item in failure["attachments"]:
        url = f"{V1}/test-runs/{failure['run_id']}/attachments/{item['id']}"
        response = client.get(url, params=params)
        assert (
            response.status_code == 200 and sha256(response.content).hexdigest() == item["sha256"]
        )
        assert client.get(url, params={"project_id": other}).status_code == 403
        timeline = client.get(url + "/timeline", params=params)
        if item["kind"] == "PLAYWRIGHT_TRACE":
            assert timeline.status_code == 200, timeline.text
            projection = timeline.json()
            assert projection["sha256"] == item["sha256"]
            assert projection["total"] >= len(projection["events"]) > 0
            assert projection["events"][0]["offset_ms"] == 0
            assert all(set(event) == {"operation", "offset_ms", "duration_ms"} for event in projection["events"])
            assert client.get(url + "/timeline", params={"project_id": other}).status_code == 403
        else:
            assert timeline.status_code == 404
        attachments[item["kind"]] = response.content
    assert attachments["SCREENSHOT"].startswith(b"\x89PNG")
    with ZipFile(BytesIO(attachments["PLAYWRIGHT_TRACE"])) as trace:
        assert trace.namelist() and all(name.endswith(".trace") for name in trace.namelist())
        events = [
            json.loads(line) for name in trace.namelist() for line in trace.read(name).splitlines()
        ]
        assert any(event["type"] == "before" for event in events)
        assert all(
            event.keys().isdisjoint({"params", "snapshot", "error", "result", "headers"})
            for event in events
        )
        assert b"@example.test" not in b"".join(trace.read(name) for name in trace.namelist())
    assert (
        _expect(client.get(f"{V1}/test-runs/{cart_run['run_id']}", params=params), 200) == cart_run
    )
    assert tool_get_test_result(project, failure["run_id"]) == failure
