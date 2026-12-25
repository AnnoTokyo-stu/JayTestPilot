"""Stdio MCP adapter that delegates to a separate loopback FastAPI process."""

import asyncio
import json
from datetime import timedelta

import httpx
from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import CallToolResult, TextContent, Tool
from pydantic import ValidationError

from integration.contracts import LocatorRequest, ProjectRequest, Request, StartRequest, TaskRequest

BASE_URL = "http://127.0.0.1:8765"
TOOLS = {
    "list_projects": ("GET", "/v1/projects", Request, "List the fixed local JayTestPilot project."),
    "get_project_context": ("GET", "/v1/project", ProjectRequest, "Describe the local Juice Shop login workflow."),
    "inspect_page": ("GET", "/v1/snapshot", ProjectRequest, "Read the reviewed public login controls."),
    "suggest_locators": ("GET", "/v1/locators", LocatorRequest, "Read verified login Locator candidates."),
    "generate_ui_script": ("POST", "/v1/scripts", ProjectRequest, "Generate the login script and return its task ID and digest for local approval."),
    "start_test_run": ("POST", "/v1/runs", StartRequest, "Queue the locally approved task. Duplicates return the same task ID."),
    "get_task_status": ("GET", "/v1/runs/{task_id}", TaskRequest, "Read the durable task status."),
    "get_test_result": ("GET", "/v1/runs/{task_id}/result", TaskRequest, "Read the terminal outcome and evidence path."),
    "cancel_test_run": ("POST", "/v1/runs/{task_id}/cancel", TaskRequest, "Request cancellation of a test task."),
}
server = Server("jaytestpilot")
ERRORS = {
    404: "Unknown task ID",
    409: "Task is awaiting local approval or its result is not ready",
    422: "Input rejected by the project schema",
    503: "Verified local evidence or workflow is unavailable",
    504: "Local workflow request timed out",
}


def tool_error(message: str) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=message)], isError=True)


def rest_result(response: httpx.Response) -> CallToolResult:
    if not response.is_success:
        message = ERRORS.get(response.status_code, "Local workflow request failed")
        return tool_error(f"HTTP {response.status_code}: {message}")
    result = response.json()
    return CallToolResult(
        content=[TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
        structuredContent=result,
    )


@server.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(name=name, description=description, inputSchema=model.model_json_schema())
        for name, (_, _, model, description) in TOOLS.items()
    ]


# Validate once in the handler so schema errors cannot repeat input values.
@server.call_tool(validate_input=False)
async def call_tool(name: str, arguments: dict) -> CallToolResult:
    tool = TOOLS.get(name)
    if tool is None:
        return tool_error("Unknown project tool")
    method, path, model, _ = tool
    try:
        data = model.model_validate(arguments).model_dump()
    except ValidationError:
        return tool_error(ERRORS[422])
    if "{task_id}" in path:
        path = path.format(task_id=data.pop("task_id"))
    try:
        timeout = timedelta(seconds=50 if name == "generate_ui_script" else 4)
        async with httpx.AsyncClient(base_url=BASE_URL, trust_env=False, timeout=timeout.total_seconds()) as client:
            response = await client.request(
                method, path, params=data if method == "GET" else None,
                json=data if method == "POST" else None,
            )
    except httpx.HTTPError as exc:
        raise RuntimeError("JayTestPilot REST backend is unavailable or timed out") from exc
    return rest_result(response)


async def main() -> None:
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


if __name__ == "__main__":
    asyncio.run(main())
