"""Local stdio bridge. Require a scoped viewer, never a local admin."""

import argparse
import os
import re
import subprocess
from pathlib import Path

BOOT = """
import asyncio
from app.mcp import server as s
cfg = s.get_settings()
if cfg.access_mode != 'token':
    raise SystemExit('Token mode required')
identity = s.authenticate(cfg.mcp_token.get_secret_value(), local=s.MCP_LOCAL, audience='mcp')
if identity.role != 'viewer' or not identity.project_scope:
    raise SystemExit('A project-scoped viewer is required')
s.TOOLS = {k:v for k,v in s.TOOLS.items() if k in s.READ_ONLY_TOOLS}
asyncio.run(s.main())
"""


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", default="jaytestpilot-local")
    parser.add_argument("--token-file", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", args.project):
        parser.error("Invalid Compose project")
    token = (
        args.token_file.read_text(encoding="utf8").strip()
        if args.token_file
        else os.environ.get("JTP_VIEWER_TOKEN", "")
    )
    if not token:
        parser.error("Set JTP_VIEWER_TOKEN or provide --token-file")
    ids = subprocess.check_output(
        [
            "docker",
            "ps",
            "-q",
            "--filter",
            "label=com.docker.compose.project=" + args.project,
            "--filter",
            "label=com.docker.compose.service=api",
        ],
        text=True,
        timeout=15,
    ).split()
    if len(ids) != 1:
        parser.error("Expected exactly one running API container")
    env = os.environ.copy()
    env.pop("JTP_VIEWER_TOKEN", None)
    env["JayTestPilot_MCP_TOKEN"] = token
    return subprocess.call(
        [
            "docker",
            "exec",
            "-i",
            "-e",
            "JayTestPilot_MCP_TOKEN",
            ids[0],
            "python",
            "-c",
            BOOT,
        ],
        env=env,
    )


if __name__ == "__main__":
    raise SystemExit(main())
