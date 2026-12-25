"""stdio MCP Server for project, task and API catalog tools."""

import asyncio
import json

import mcp.types as types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from pydantic import ValidationError

from app.core.config import get_settings
from app.core.errors import DomainError
from app.flow_contract import FlowCreate, PreflightCreate
from app.knowledge import SearchRequest
from app.mcp.tools import READ_ONLY_TOOLS, TOOLS, PlanRunStart
from app.schemas import ApiDependencyCreate, ApiSpecImport
from app.security.access import (
    MCP_LOCAL,
    EnterpriseIdentity,
    authenticate,
    authorize,
    current_identity,
    grants,
    require_default_project,
)
from app.security.content import safe_output
from app.security.secrets import redact
from app.skills import Lookup as SkillLookup
from app.test_plans import PlanCreate, SuiteCreate

PROJECT_ID = {
    "type": "object",
    "properties": {"project_id": {"type": "string"}},
    "required": ["project_id"],
    "additionalProperties": False,
}

SCHEMAS = {
    "get_project_skill": SkillLookup.model_json_schema(),
    "get_project_knowledge": SearchRequest.model_json_schema(),
    "list_projects": {"type": "object", "properties": {}, "additionalProperties": False},
    "get_project_context": PROJECT_ID,
    "list_project_environments": PROJECT_ID,
    "get_task_status": {
        "type": "object",
        "properties": {"task_id": {"type": "string"}, "project_id": {"type": "string"}},
        "required": ["task_id"],
        "additionalProperties": False,
    },
    "get_api_dependency_graph": PROJECT_ID,
    "import_openapi": ApiSpecImport.model_json_schema(),
    "propose_api_dependency": ApiDependencyCreate.model_json_schema(),
    "create_api_business_flow": FlowCreate.model_json_schema(),
    "run_preflight": PreflightCreate.model_json_schema(),
    "get_preflight_status": {
        "type": "object",
        "properties": {"project_id": {"type": "string"}, "preflight_id": {"type": "string"}},
        "required": ["project_id", "preflight_id"],
        "additionalProperties": False,
    },
    "get_test_result": {
        "type": "object",
        "properties": {"project_id": {"type": "string"}, "run_id": {"type": "string"}},
        "required": ["project_id", "run_id"],
        "additionalProperties": False,
    },
    "get_prd_trace": {
        "type": "object",
        "properties": {"project_id": {"type": "string"}, "document_id": {"type": "string"}},
        "required": ["project_id", "document_id"],
        "additionalProperties": False,
    },
    "get_page_snapshot": {
        "type": "object",
        "properties": {"project_id": {"type": "string"}, "snapshot_id": {"type": "string"}},
        "required": ["project_id", "snapshot_id"],
        "additionalProperties": False,
    },
    "create_test_suite": SuiteCreate.model_json_schema(),
    "create_test_plan": PlanCreate.model_json_schema(),
    "start_plan_run": PlanRunStart.model_json_schema(),
    "get_plan_run": {
        "type": "object",
        "properties": {"project_id": {"type": "string"}, "run_id": {"type": "string"}},
        "required": ["project_id", "run_id"],
        "additionalProperties": False,
    },
    "list_shared_fixtures": PROJECT_ID,
    "get_case_version_diff": {
        "type": "object",
        "properties": {
            "project_id": {"type": "string"}, "version_id": {"type": "string"},
            "compare_to": {"type": "string"},
        },
        "required": ["project_id", "version_id", "compare_to"],
        "additionalProperties": False,
    },
    "get_requirement_coverage": {
        "type": "object",
        "properties": {"project_id": {"type": "string"}, "document_id": {"type": "string"}},
        "required": ["project_id"],
        "additionalProperties": False,
    },
}
del SCHEMAS["propose_api_dependency"]["properties"]["source"]
del SCHEMAS["run_preflight"]["properties"]["mode"]
del SCHEMAS["run_preflight"]["properties"]["authorize_connectivity"]

DESCRIPTIONS = {
    "get_project_skill": "按项目和标识读取当前已验证、已发布且获准公开的 Skill 及修订和检查项（只读）",
    "get_project_knowledge": "查询项目当前已发布且获准提供给云端的知识证据，返回原文摘录及版本位置（只读）",
    "list_projects": "列出测试项目（只读）",
    "get_project_context": "获取项目上下文与环境摘要（只读，不含 Secret 明文）",
    "list_project_environments": "列出项目环境（只读）",
    "get_task_status": "查询任务状态，与 REST 同一数据源（只读）",
    "get_api_dependency_graph": "查询项目 API 操作及依赖候选与审核状态（只读）",
    "import_openapi": "从本地合成文本导入或复用 OpenAPI 规格版本",
    "propose_api_dependency": "提交 AI 建议的依赖候选，人工审核后才能采用",
    "create_api_business_flow": "创建一个顺序 API 业务流草稿及其新版本",
    "run_preflight": "对指定业务流和项目环境执行离线静态预检",
    "get_preflight_status": "查询预检与人工审核状态（只读）",
    "get_test_result": "查询 API/Web 执行、版本追踪和脱敏证据元数据（只读）",
    "get_prd_trace": "查询 PRD 来源定位、需求、用例版本与人工审核状态（只读）",
    "get_page_snapshot": "查询真实浏览器记录的 Locator 唯一性证据（只读）",
    "create_test_suite": "创建有序测试套件版本",
    "create_test_plan": "创建引用测试套件版本的串行测试计划",
    "start_plan_run": "按执行顺序提交已由本地操作者批准的工件，必须提供幂等键，不提供审批操作",
    "get_plan_run": "查询混合计划的执行顺序、各次尝试与脱敏证据（只读）",
    "list_shared_fixtures": "查询项目内公共 Fixture 的版本、摘要和审批状态（只读）",
    "get_case_version_diff": "比较同一测试用例两个版本的字段差异（只读）",
    "get_requirement_coverage": "查询需求、用例版本、脚本和运行的基础覆盖（只读）",
}

server = Server("JayTestPilot")


@server.list_tools()
async def list_tools() -> list[types.Tool]:
    await asyncio.to_thread(
        authenticate, get_settings().mcp_token.get_secret_value(), local=MCP_LOCAL, audience="mcp",
    )
    return [
        types.Tool(name=name, description=DESCRIPTIONS[name], inputSchema=SCHEMAS[name])
        for name in TOOLS
    ]


@server.call_tool()
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
    handler = TOOLS.get(name)
    if handler is None:
        raise ValueError(f"unknown tool: {name}")
    try:
        identity = await asyncio.to_thread(
            authenticate, get_settings().mcp_token.get_secret_value(), local=MCP_LOCAL, audience="mcp",
        )
        raw_project = arguments.get("project_id")
        project_id = raw_project if isinstance(raw_project, str) else None
        authorize(
            identity, "read" if name in READ_ONLY_TOOLS else "operate",
            project_id, scoped=name != "list_projects",
        )
        if not isinstance(identity, EnterpriseIdentity):
            await asyncio.to_thread(require_default_project, project_id)
        context = current_identity.set(identity)
        try:
            result = await asyncio.to_thread(handler, **arguments)
        finally:
            current_identity.reset(context)
    except DomainError as exc:
        # 只回传结构化错误码，不转发后端内部错误体。
        result = {"error": {"code": exc.code, "message": exc.message}}
    except ValidationError:
        result = {"error": {"code": "VALIDATION_ERROR", "message": "invalid tool arguments"}}
    return [
        types.TextContent(type="text", text=json.dumps(safe_output(redact(result)), ensure_ascii=False, default=lambda _: "[object]"))
    ]


async def main() -> None:
    settings = get_settings()
    if settings.access_mode == "token":
        grants(settings.access_grants.get_secret_value())
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
