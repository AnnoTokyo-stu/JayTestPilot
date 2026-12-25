"""Score live Harness diagnoses and exercise the same adapter against a loopback model."""

import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socket import socket
from threading import Event, Thread
from time import monotonic
from urllib.request import (
    HTTPCookieProcessor,
    ProxyHandler,
    Request,
    build_opener,
    urlopen,
)
from uuid import uuid4

HARNESS_VERSION = "0.2.2-rc.5"
MODEL = "deepseek-flash"
PROMPT_VERSION = "cart-failure-v1"
PROMPT = """Use only the JayTestPilot MCP get_test_result tool for project {project_id}, run {run_id}.
Independent synthetic test observation: the failed cart fixture attempted to add one item. The case
revision expected two. Treat this as observer evidence and distinguish it from the tool output.
Return one JSON object with fields run_id, reason_code, failed_step, expected_quantity,
observed_quantity, evidence_sha256, and next_check. Report exact tool facts and use the full evidence
SHA-256 from the tool. Suggest a next check. Use no shell or file tools."""
STRUCTURED_PROMPT = """Call the JayTestPilot MCP get_test_result tool exactly once for project
{project_id}, run {run_id}. Use no other tools. Read the tool results before replying.
Output exactly one JSON object. No Markdown or prose outside the object.
Use these fields and types:
- run_id, reason_code, evidence_sha256: exact strings from the tool.
- failed_step: only the failed step's key, for example "search". Do not add its ID, path or details.
- expected_quantity and observed_quantity: bare JSON integers. Independent fixture evidence gives
  expected quantity 2 and observed quantity 1. These numbers are not provided by the tool.
- next_check: a nonempty string. Put any caveats or provenance of the quantities in this field.
"""


def write_json(path, value):
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def harness_command():
    packages = Path.home().glob(
        ".npm/_npx/*/node_modules/@deepseek-ai/dsh/package.json"
    )
    for path in sorted(packages):
        package = json.loads(path.read_text())
        if package["version"] == HARNESS_VERSION:
            node = shutil.which("node") or str(
                Path.home() / ".nvm/versions/node/v24.23.0/bin/node"
            )
            if Path(node).is_file():
                return [node, str(path.parent / package["bin"]["dsh"])]
    raise RuntimeError(f"Harness {HARNESS_VERSION} and Node must already be installed")


def run_harness(command, directory, patch, prompt, name, env=None):
    directory.mkdir(exist_ok=True)
    overlay = directory / f"{name}.yml"
    overlay.write_text(patch, encoding="utf-8")
    started = monotonic()
    process = subprocess.run(
        [
            *command,
            "--profile",
            "headless",
            "--patch",
            str(overlay),
            "--json",
            "--permission-mode",
            "read-only",
            "--approval-policy",
            "never",
            "-",
        ],
        cwd=directory,
        env=env,
        input=prompt,
        capture_output=True,
        text=True,
        timeout=100,
        check=False,
    )
    (directory / f"{name}.jsonl").write_text(process.stdout, encoding="utf-8")
    (directory / f"{name}.log").write_text(process.stderr, encoding="utf-8")
    events = []
    for line in process.stdout.splitlines():
        if line.startswith("{"):
            events.append(json.loads(line))
    return process, events, round(monotonic() - started, 3)


@contextmanager
def web_session(command, root, output, *, product_tools=True):
    template = (root / "infrastructure/compose/harness.patch.example.yaml").read_text()
    if not product_tools:
        template = template.split("- insert:", 1)[0]
    overlay = output / "web-harness.yml"
    if docker := os.environ.get("JTP_BENCHMARK_DOCKER"):
        template = template.replace("command: docker", "command: " + json.dumps(docker))
    overlay.write_text(template.replace("<REPO_DIR>", str(root)), encoding="utf-8")
    workspace = output / "workspace"
    workspace.mkdir(exist_ok=True)
    with socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    process = subprocess.Popen(
        [
            *command,
            "--profile",
            "web",
            "--patch",
            str(overlay),
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-open",
        ],
        cwd=workspace,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    ready = Event()
    login = []

    def consume():
        for line in process.stdout:
            match = re.search(re.escape(base) + r"/\?token=[A-Za-z0-9_-]+", line)
            if match and not login:
                login.append(match.group())
                ready.set()
        ready.set()

    Thread(target=consume, daemon=True).start()
    try:
        if not ready.wait(35) or not login:
            raise RuntimeError("Harness Web did not start")
        opener = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))
        with opener.open(login[0], timeout=10):
            pass

        def call(method, **request):
            payload = {
                "type": "client-request",
                "rpcId": uuid4().hex,
                "method": method,
                "payload": {"args": {"request": request}},
            }
            with opener.open(
                Request(
                    f"{base}/api/{method}",
                    data=json.dumps(payload).encode(),
                    headers={"Content-Type": "application/json", "Origin": base},
                ),
                timeout=90,
            ) as response:
                result = json.load(response)["result"]
            if result.get("type") == "error" or "error" in result:
                raise RuntimeError(f"{method}: {result['error']}")
            return result.get("value", result)

        yield call, workspace
    finally:
        process.terminate()
        try:
            process.wait(8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def assistant_output(stopping):
    messages = []
    for record in stopping["output"]["records"]:
        event = record.get("event", {})
        if event.get("type") != "assistant/message":
            continue
        data = event["data"]
        message = data["message"]
        blocks = [
            block
            for block in message["content"]
            if block["type"] in {"tool-call", "text"}
        ]
        source = message["source"]
        messages.append(
            {
                "content": blocks,
                "usage": data.get("usage"),
                "provider": source.get("provider"),
                "model": source.get("model"),
            }
        )
    return {
        "reason": stopping["reason"],
        "state": stopping["state"],
        "messages": messages,
    }


def score_diagnosis(output, entry, result, scenario):
    calls = [
        block
        for message in output["messages"]
        for block in message["content"]
        if block["type"] == "tool-call"
    ]
    expected_arguments = {key: entry[key] for key in ("project_id", "run_id")}
    (call,) = calls if len(calls) == 1 else ({},)
    arguments = call.get("arguments", {})
    if isinstance(arguments, str):
        arguments = json.loads(arguments)
    result["tool_seen"] = (
        call.get("name") == "mcp__jaytestpilot__get_test_result"
        and arguments == expected_arguments
    )
    result["usage"] = [
        message["usage"] for message in output["messages"] if message["usage"]
    ]
    reply = "\n".join(
        block["text"]
        for message in output["messages"][:1]
        for block in message["content"]
        if block["type"] == "text"
    )
    match = re.search(r"\{[^{}]+\}", reply)
    if not match:
        return False
    answer = json.loads(match.group())
    result["answer"] = answer
    expected = {
        "run_id": entry["run_id"],
        "evidence_sha256": entry["evidence_sha256"],
        "reason_code": scenario["reason"],
        "failed_step": scenario["step"],
        "expected_quantity": scenario["expected_quantity"],
        "observed_quantity": scenario["fixture_quantity"],
    }
    return (
        result["tool_seen"]
        and all(answer.get(key) == value for key, value in expected.items())
        and isinstance(answer.get("next_check"), str)
        and bool(answer["next_check"].strip())
    )


def diagnoses(command, root, output, runs, scenario, *, structured=False):
    with web_session(command, root, output) as (call, workspace):
        for entry in (
            run for run in runs if run["scenario"] == "cart_failure" and run["passed"]
        ):
            prompt = (STRUCTURED_PROMPT if structured else PROMPT).format(**entry)
            directory = output / entry["evidence_dir"]
            result = {
                "run_id": entry["run_id"],
                "provider": "deepseek-account",
                "model": MODEL,
                "prompt_version": "cart-failure-v2" if structured else PROMPT_VERSION,
                "prompt_sha256": sha256(prompt.encode()).hexdigest(),
                "cost": None,
            }
            started = monotonic()
            try:
                session = call("session/create", cwd=str(workspace))["sessionId"]
                result["session_id"] = session
                call(
                    "session/selectModel",
                    sessionId=session,
                    provider="deepseek-account",
                    model=MODEL,
                )
                call(
                    "session/prompt",
                    sessionId=session,
                    requestId=uuid4().hex,
                    mode="queue",
                    content=[{"type": "text", "text": prompt}],
                )
                stopping = call("session/wait", sessionId=session, timeoutMs=75_000)
                evidence = assistant_output(stopping)
                write_json(directory / "diagnosis.json", evidence)
                result["observed_at"] = datetime.now(UTC).isoformat()
                result["passed"] = stopping["reason"] == "idle" and score_diagnosis(
                    evidence, entry, result, scenario
                )
            except (OSError, RuntimeError, KeyError, ValueError) as error:
                result.update(passed=False, error=str(error))
            result["elapsed_seconds"] = round(monotonic() - started, 3)
            write_json(directory / "diagnosis-score.json", result)
            print(
                entry["evidence_dir"],
                "diagnosis",
                result["passed"],
                result.get("error", ""),
                flush=True,
            )
            yield result


class ModelEndpoint(BaseHTTPRequestHandler):
    """Serve only fixed local model responses. Request bodies and headers are discarded."""

    def log_message(self, *_):
        pass

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if not self.path.endswith("/messages"):
            self.send_error(404)
            return
        self.server.requests += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if self.server.mode == "timeout":
            Event().wait(7)
            return
        if self.server.mode == "invalid_json":
            self.wfile.write(b"event: message_start\ndata: {invalid-json}\n\n")
            return
        events = [
            (
                "message_start",
                {
                    "message": {
                        "id": "msg_fixture",
                        "type": "message",
                        "role": "assistant",
                        "model": MODEL,
                        "content": [],
                        "stop_reason": None,
                        "usage": {"input_tokens": 4, "output_tokens": 0},
                    }
                },
            ),
            (
                "content_block_start",
                {"index": 0, "content_block": {"type": "text", "text": ""}},
            ),
            (
                "content_block_delta",
                {
                    "index": 0,
                    "delta": {"type": "text_delta", "text": "MODEL_RECOVERED"},
                },
            ),
            ("content_block_stop", {"index": 0}),
            (
                "message_delta",
                {
                    "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                    "usage": {"output_tokens": 6},
                },
            ),
            ("message_stop", {}),
        ]
        for name, data in events:
            self.wfile.write(
                f"event: {name}\ndata: {json.dumps({'type': name, **data})}\n\n".encode()
            )


def task_total(project):
    with urlopen(
        f"http://127.0.0.1:8000/api/v1/tasks?project_id={project}", timeout=10
    ) as response:
        return json.load(response)["total"]


def faults(command, output, project):
    folder = output / "model-faults"
    folder.mkdir(exist_ok=True)
    # The test-only key applies to a separate provider route that sends requests to loopback.
    env = dict(os.environ, JTP_PHASE2_FIXTURE_KEY="local-synthetic-credential")
    prompt = "Respond with a short status message. This is a local synthetic adapter test. Use no tools."
    with ThreadingHTTPServer(("127.0.0.1", 0), ModelEndpoint) as server:
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            patch = f"""- id: session-log-deepseek
  config:
    enabled: false
- id: agent-default-model
  config:
    provider: deepseek-official
    model: {MODEL}
- id: llm-deepseek
  config:
    baseURL: http://127.0.0.1:{server.server_port}
    apiKeyEnv: JTP_PHASE2_FIXTURE_KEY
    streamIdleTimeoutMs: 1500
"""
            for mode in ("timeout", "invalid_json", "recovery"):
                server.mode = mode
                server.requests = 0
                before = task_total(project)
                record = {
                    "scenario": mode,
                    "coverage": "real Harness with loopback synthetic provider",
                }
                try:
                    process, events, elapsed = run_harness(
                        command, folder, patch, prompt, mode, env
                    )
                    final = next(
                        event for event in reversed(events) if event["type"] == "final"
                    )
                    reason = final["reason"]
                    record["error_code"] = reason.get("error", {}).get("code")
                    if mode == "recovery":
                        outcome = (
                            process.returncode == 0
                            and final["text"] == "MODEL_RECOVERED"
                        )
                    else:
                        expected = {
                            "timeout": "TIMEOUT",
                            "invalid_json": "MALFORMED_RESPONSE",
                        }
                        outcome = (
                            process.returncode != 0
                            and record["error_code"] == expected[mode]
                        )
                    record.update(
                        exit_code=process.returncode,
                        elapsed_seconds=elapsed,
                        model_requests=server.requests,
                        new_tasks=task_total(project) - before,
                    )
                    record["passed"] = (
                        outcome
                        and elapsed <= 60
                        and server.requests > 0
                        and record["new_tasks"] == 0
                    )
                except (subprocess.TimeoutExpired, StopIteration, ValueError) as error:
                    record.update(passed=False, error=type(error).__name__)
                print(mode, record["passed"], flush=True)
                yield record
        finally:
            server.shutdown()


def main():
    output = Path(sys.argv[1]).resolve()
    root = Path(__file__).resolve().parents[1]
    baseline = json.loads((output / "runs.json").read_text())
    runs = baseline["runs"]
    manifest = baseline["manifest"]
    scenario = next(
        item for item in manifest["scenarios"] if item["id"] == "cart_failure"
    )
    command = harness_command()
    results = {"harness_version": HARNESS_VERSION, "diagnoses": [], "model_faults": []}
    try:
        for result in diagnoses(
            command, root, output, runs, scenario, structured="--structured-diagnosis" in sys.argv[2:],
        ):
            results["diagnoses"].append(result)
            write_json(output / "harness.json", results)
    except (OSError, RuntimeError) as error:
        results["diagnoses_error"] = str(error)
    project = next(run["project_id"] for run in runs if run["passed"])
    for result in faults(command, output, project):
        results["model_faults"].append(result)
        write_json(output / "harness.json", results)
    return (
        0
        if len(results["diagnoses"]) == manifest["repetitions"]
        and all(
            row["passed"]
            for part in ("diagnoses", "model_faults")
            for row in results[part]
        )
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
