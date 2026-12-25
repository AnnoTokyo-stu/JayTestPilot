"""One shot, socket-free runner. Receive the approved script and Secret via stdin."""

import hashlib
import json
import os
import re
import select
import sys
from pathlib import Path

import pytest

MAX_INPUT = 1_000_000


def main() -> int:
    if not select.select([sys.stdin.buffer], [], [], 10)[0]:
        return 4
    raw = sys.stdin.buffer.readline(MAX_INPUT + 1)
    if len(raw) > MAX_INPUT:
        return 4
    try:
        job = json.loads(raw)
        script = job["script"]
        run_id = job["run_id"]
        if not re.fullmatch(r"run_[a-f0-9]{24}", run_id):
            return 4
        if hashlib.sha256(script.encode()).hexdigest() != job["sha256"]:
            return 4
        os.environ["JAYTESTPILOT_ORDER_TOKEN"] = job["order_token"]
        os.environ["JAYTESTPILOT_RUN_ID"] = run_id
    except (KeyError, TypeError, ValueError):
        return 4
    path = Path("/tmp/test_approved_flow.py")
    path.write_text(script, encoding="utf-8")
    return int(pytest.main([str(path), "-q", "-s", "-p", "no:cacheprovider", "--tb=no"]))


if __name__ == "__main__":
    sys.exit(main())
