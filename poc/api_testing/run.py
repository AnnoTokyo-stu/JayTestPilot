"""Start a loopback Order Demo, import its live contract and run generated tests."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree

import requests
import yaml

from api_testing.generate import write_artifacts
from api_testing.openapi import load
from api_testing.runtime import BASE_URL_ENV, RUN_DIR_ENV, TOKEN_ENV

POC = Path(__file__).resolve().parents[1]
ROOT = POC.parent


def new_run() -> Path:
    now = datetime.now(UTC)
    directory = ROOT / "artifacts/runs" / f"run_{now:%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex[:6]}"
    directory.mkdir(parents=True)
    return directory


def wait_for_contract(process: subprocess.Popen, log: Path) -> tuple[str, dict]:
    deadline = time.monotonic() + 25
    with requests.Session() as session:
        session.trust_env = False
        while process.poll() is None and time.monotonic() < deadline:
            match = re.search(r"Uvicorn running on (http://127\.0\.0\.1:\d+)", log.read_text(encoding="utf-8"))
            if match:
                origin = match[1]
                response = session.get(origin + "/openapi.json", timeout=2, allow_redirects=False)
                response.raise_for_status()
                return origin, response.json()
            time.sleep(0.1)
    raise RuntimeError(f"Order Demo did not become ready; see {log}")


@contextmanager
def serve(run_dir: Path) -> Iterator[tuple[dict[str, str], dict]]:
    env = os.environ | {TOKEN_ENV: secrets.token_urlsafe(32), RUN_DIR_ENV: str(run_dir)}
    log = run_dir / "sut.log"
    with (
        log.open("wb") as handle,
        subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "api_testing.orders:app", "--host", "127.0.0.1", "--port", "0"],
            cwd=POC, env=env, stdout=handle, stderr=subprocess.STDOUT,
        ) as process,
    ):
        try:
            origin, document = wait_for_contract(process, log)
            yield env | {BASE_URL_ENV: origin}, document
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()


def run_check(run_dir: Path, name: str, args: list[str], env: dict[str, str]) -> int:
    log = run_dir / f"{name}.log"
    with log.open("wb") as handle:
        status = subprocess.run(
            [sys.executable, "-m", *args], cwd=POC, env=env, stdout=handle,
            stderr=subprocess.STDOUT, check=False,
        )
    print(log.read_text(encoding="utf-8", errors="replace"), end="")
    return status.returncode


def dump(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    run_dir = new_run()
    print(f"Evidence: {run_dir}", flush=True)
    summary = {"run_id": run_dir.name, "status": "error"}
    metadata = {"run_id": run_dir.name, "tool": "JayTestPilot POC-10", "started_at": datetime.now(UTC).isoformat()}
    try:
        with serve(run_dir) as (env, document):
            metadata["sut"] = env[BASE_URL_ENV]
            openapi_json = run_dir / "openapi.json"
            openapi_yaml = run_dir / "openapi.yaml"
            dump(openapi_json, document)
            openapi_yaml.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
            contract = load(openapi_json)
            if contract != load(openapi_yaml):
                raise RuntimeError("JSON and YAML imports differ")
            script = str(write_artifacts(contract, run_dir))
            for name, args in (
                ("ruff", ["ruff", "check", "--config", "pyproject.toml", script]),
                ("collection", ["pytest", "-c", "pyproject.toml", "--collect-only", "-q", script]),
            ):
                if run_check(run_dir, name, args, env):
                    raise RuntimeError(f"{name} failed")
            junit = run_dir / "pytest.xml"
            rc = run_check(
                run_dir, "pytest", ["pytest", "-c", "pyproject.toml", "-q", script, f"--junitxml={junit}"], env
            )
            suite = ElementTree.parse(junit).getroot().find("testsuite")
            if suite is None:
                raise RuntimeError("Pytest did not write a testsuite summary")
            total = int(suite.attrib["tests"])
            failed = int(suite.attrib["failures"]) + int(suite.attrib["errors"])
            skipped = int(suite.attrib["skipped"])
            summary.update(
                status="passed" if rc == 0 and skipped == 0 else "failed",
                total=total, passed=total - failed - skipped, failed=failed, skipped=skipped,
                operations=len(contract["operations"]),
            )
            return 0 if summary["status"] == "passed" else (rc or 1)
    finally:
        metadata["finished_at"] = datetime.now(UTC).isoformat()
        dump(run_dir / "metadata.json", metadata)
        dump(run_dir / "summary.json", summary)


if __name__ == "__main__":
    sys.exit(main())
