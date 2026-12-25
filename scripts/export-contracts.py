"""Export the running application's REST and stdio MCP contracts, without a database."""

import argparse
import json
from pathlib import Path

from app.main import app
from app.mcp.server import DESCRIPTIONS, SCHEMAS
from app.mcp.tools import READ_ONLY_TOOLS, TOOLS


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    destination = parser.parse_args().output
    destination.mkdir(parents=True, exist_ok=True)
    contract = {
        "transport": "stdio",
        "tools": [
            {
                "name": name,
                "description": DESCRIPTIONS[name],
                "inputSchema": SCHEMAS[name],
                "read_only": name in READ_ONLY_TOOLS,
            }
            for name in sorted(TOOLS)
        ],
    }
    for filename, content in (("openapi.json", app.openapi()), ("mcp-tools.json", contract)):
        (destination / filename).write_text(
            json.dumps(content, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
