"""Evaluate the additional Skill templates against project evidence."""

from sqlalchemy import select

from app import web_assets
from app.flow_compile import canonical, sha256
from app.models import (
    ApiOperation,
    DocumentRequirement,
    PreflightRun,
    ProjectDocument,
    TestCaseVersion,
)
from app.prd import scoped

TEMPLATES = {
    "TEST_DESIGN": {
        "title": "测试设计",
        "checks": {
            "REQUIREMENT_TRACE": "用例追溯到已评审需求、原文位置和文档修订",
            "EXECUTABLE_STEPS": "填写可执行步骤",
            "EXPECTED_RESULT": "填写可复核的预期结果",
        },
    },
    "LOCATOR_ANALYSIS": {
        "title": "Locator 分析",
        "checks": {
            "SNAPSHOT_PROOF": "关联已完成的真实浏览器检查与基线",
            "UNIQUE_SCOPE": "目标处于唯一范围且控件只有一个",
            "VERIFIED_CANDIDATE": "至少一个候选唯一且确实命中目标",
        },
    },
    "API_TESTING": {
        "title": "通用 API 测试",
        "checks": {
            "PINNED_CONTRACT": "已通过预检，操作与 OpenAPI 修订一致",
            "HTTP_EXPECTATION": "每个步骤具有契约支持的预期 HTTP 状态",
            "BUSINESS_ASSERTION": "至少有一条业务响应断言",
        },
    },
}


def _test_design(session, project_id, target):
    case = scoped(session.get(TestCaseVersion, target), project_id)
    requirement = scoped(session.get(DocumentRequirement, case.requirement_id), project_id)
    document = scoped(session.get(ProjectDocument, requirement.document_id), project_id)
    return (
        "CASE",
        {
            "REQUIREMENT_TRACE": bool(
                requirement.review_status == "REVIEWED" and case.source_location
            ),
            "EXECUTABLE_STEPS": bool(case.steps and all(step.strip() for step in case.steps)),
            "EXPECTED_RESULT": bool(case.expected and case.expected.strip()),
        },
        {
            "source_id": document.id,
            "source_revision": document.revision,
            "source_sha256": document.sha256,
            "requirement_id": requirement.id,
            "location": case.source_location,
            "target_revision": case.revision,
        },
    )


def _locator(session, project_id, target):
    snapshot = web_assets.get_asset(session, project_id, target, "SNAPSHOT")
    task = web_assets._scoped_task(session, snapshot)
    check = snapshot.ir.get("locator_check", {})
    detail = snapshot.detail or {}
    return (
        "LOCATOR_CHECK",
        {
            "SNAPSHOT_PROOF": bool(
                task and task.status == "SUCCEEDED" and check.get("baseline_id") and detail
            ),
            "UNIQUE_SCOPE": detail.get("scope_count") == detail.get("control_count") == 1,
            "VERIFIED_CANDIDATE": any(
                candidate["count"] == 1 and candidate["verified"]
                for candidate in detail.get("candidates", {}).values()
            ),
        },
        {
            "source_id": check.get("source_script_id"),
            "baseline_id": check.get("baseline_id"),
            "target_sha256": snapshot.digest,
            "observations_sha256": sha256(canonical(detail)),
        },
    )


def _status_declared(operation, status):
    return bool(
        {str(status), f"{status // 100}XX", "DEFAULT"}
        & {key.upper() for key in operation.responses}
    )


def _api(session, project_id, target):
    proof = scoped(session.get(PreflightRun, target), project_id)
    steps = (proof.ir or {}).get("steps", [])
    operations = {
        operation.id: operation
        for operation in session.scalars(
            select(ApiOperation).where(
                ApiOperation.project_id == project_id,
                ApiOperation.id.in_([step["operation_id"] for step in steps]),
            )
        )
    }
    pinned = (
        proof.status == "PASSED"
        and bool(steps)
        and all(
            (op := operations.get(step["operation_id"])) is not None
            and (op.api_spec_id, op.method.upper(), op.path)
            == (step["api_spec_id"], step["method"].upper(), step["path"])
            for step in steps
        )
    )
    expected = pinned and all(
        _status_declared(operations[step["operation_id"]], step["expected_status"])
        for step in steps
    )
    return (
        "PREFLIGHT",
        {
            "PINNED_CONTRACT": pinned,
            "HTTP_EXPECTATION": expected,
            "BUSINESS_ASSERTION": any(step.get("assertions") for step in steps),
        },
        {
            "flow_id": proof.flow_id,
            "target_sha256": proof.digest,
            "api_spec_ids": sorted({op.api_spec_id for op in operations.values()}),
        },
    )


APPLICATIONS = {"TEST_DESIGN": _test_design, "LOCATOR_ANALYSIS": _locator, "API_TESTING": _api}
