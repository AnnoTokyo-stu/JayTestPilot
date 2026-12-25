import asyncio
import json
import os
import subprocess
import time

import run as r
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

d = r.d
o = d.out
args = [
    "exec",
    "-i",
    "-e",
    "JayTestPilot_MCP_TOKEN",
    d.names[d.src] + "-api-1",
    "python",
    "-m",
    "app.mcp.server",
]
plan = d.read(o / "plan.json")
web = d.read(o / "web.json")


def env(role):
    return {**os.environ, "JayTestPilot_MCP_TOKEN": r.credentials(role)}


async def sdk():
    async with (
        stdio_client(
            StdioServerParameters(command="docker", args=args, env=env("viewer"))
        ) as io,
        ClientSession(*io) as c,
    ):
        await c.initialize()
        tools = [t.name for t in (await c.list_tools()).tools]

        async def call(name, **params):
            result = await c.call_tool(name, params)
            return json.loads(result.content[0].text)

        projects = [t["project_id"] for t in (await call("list_projects"))["projects"]]
        denied = await call("start_plan_run", **plan)
        proof = {"tools": tools, "projects": projects, "denied": denied, "runs": []}
        assert "error" in denied and plan["project_id"] in projects
        for item in web:
            p = item["project"]
            task = await call("get_task_status", task_id=item["task"], project_id=p)
            run = await call("get_test_result", run_id=item["run"], project_id=p)
            rest = (
                d.login(d.src)
                .get(
                    d.endpoint(d.src) + "/test-runs/" + item["run"],
                    params={"project_id": p},
                    timeout=15,
                )
                .json()
            )
            assert (
                task["status"] == item["status"] == run["status"]
                and run["task_id"] == item["task"]
            )
            assert run["evidence"] == rest["evidence"]
            proof["runs"].append(
                [run["run_id"], task["task_id"], run["status"], run["evidence"]]
            )
        d.write(o / "sdk.json", proof)


def wire():
    def req(i, m, p):
        return (
            json.dumps(
                {"jsonrpc": "2.0", "method": m, "params": p, **({"id": i} if i else {})}
            )
            + "\n"
        )

    proc = subprocess.Popen(
        ["docker", *args],
        env=env("operator"),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )

    def call(i, m, params):
        proc.stdin.write(req(i, m, params))
        proc.stdin.flush()
        if i:
            return json.loads(proc.stdout.readline())["result"]

    try:
        call(
            1,
            "initialize",
            {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "p710-stdio", "version": "1"},
            },
        )
        call(None, "notifications/initialized", {})
        tools = [t["name"] for t in call(2, "tools/list", {})["tools"]]

        def tool(i, n, a):
            return json.loads(
                call(i, "tools/call", {"name": n, "arguments": a})["content"][0]["text"]
            )

        projects = [p["project_id"] for p in tool(3, "list_projects", {})["projects"]]
        assert plan["project_id"] in projects
        started = tool(4, "start_plan_run", plan)
        d.write(
            o / "wire.json", {"projects": projects, "tools": tools, "started": started}
        )
        for i in range(90):
            report = tool(
                i + 5,
                "get_plan_run",
                {"project_id": plan["project_id"], "run_id": started["task_id"]},
            )
            if report["status"] not in ["QUEUED", "RUNNING", "PENDING"]:
                break
            time.sleep(0.5)
        d.write(
            o / "report.json",
            {k: report[k] for k in ["task_id", "status", "summary", "project_id"]},
        )
        assert report["status"] == "SUCCEEDED"
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)


asyncio.run(sdk())
wire()
