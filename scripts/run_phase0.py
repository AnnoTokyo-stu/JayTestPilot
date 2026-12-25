"""Run one pytest session against the pinned loopback Juice Shop fixture."""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "http://127.0.0.1:3000"
SUT_VERSION = "20.5.0"


def wait_until_ready(process: subprocess.Popen) -> None:
    opener = build_opener(ProxyHandler({}))
    deadline = time.monotonic() + 60
    while process.poll() is None and time.monotonic() < deadline:
        try:
            with opener.open(BASE_URL, timeout=1) as response:
                if response.status == 200 and b"OWASP Juice Shop" in response.read():
                    return
        except (URLError, TimeoutError):
            pass
        time.sleep(0.25)
    raise RuntimeError(f"Juice Shop did not become ready (exit={process.poll()})")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sut_dir", type=Path, help="Extracted, dedicated Juice Shop 20.5.0 release")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    sut_dir = args.sut_dir.resolve()
    version = json.loads((sut_dir / "package.json").read_text(encoding="utf-8"))["version"]
    if version != SUT_VERSION:
        parser.error(f"expected Juice Shop {SUT_VERSION}, got {version}")
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 3000)) == 0:
            parser.error("loopback port 3000 is already in use")

    now = datetime.now(UTC)
    run_id = f"run_{now:%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex[:6]}"
    artifacts = Path(os.environ.get("ARTIFACTS_DIR", ROOT / "artifacts")).resolve()
    run_dir = artifacts / "runs" / run_id
    run_dir.mkdir(parents=True)
    print(f"Evidence: {run_dir}", flush=True)
    env = os.environ | {
        "PORT": "3000",
        "SUT_UI_BASE_URL": BASE_URL,
        "ARTIFACTS_DIR": str(artifacts),
        "JAYTESTPILOT_RUN_ID": run_id,
    }
    with (
        (run_dir / "sut.log").open("wb") as sut_log,
        subprocess.Popen(
            ["node", "--require", str(ROOT / "scripts/loopback-sut.cjs"), "build/app.js"],
            cwd=sut_dir,
            env=env,
            stdout=sut_log,
            stderr=subprocess.STDOUT,
        ) as process,
    ):
        try:
            wait_until_ready(process)
            with (run_dir / "pytest.log").open("wb") as pytest_log:
                result = subprocess.run(
                    [sys.executable, "-m", "pytest", *args.pytest_args],
                    cwd=ROOT / "poc",
                    env=env,
                    stdout=pytest_log,
                    stderr=subprocess.STDOUT,
                    check=False,
                )
            print((run_dir / "pytest.log").read_text(encoding="utf-8", errors="replace"))
            return result.returncode
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()


if __name__ == "__main__":
    sys.exit(main())
