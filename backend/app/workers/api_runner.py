"""Local trusted Docker launcher with one dedicated network per synthetic SUT."""

import base64
import hashlib
import json
import os

from docker import DockerClient
from docker.errors import DockerException, NotFound
from docker.types import LogConfig

from app.core.config import get_settings
from app.security import targets

STEP_PREFIX = b"JTP_STEP "
WEB_ATTACHMENTS = {
    "SCREENSHOT": b"\x89PNG\r\n\x1a\n",
    "PLAYWRIGHT_TRACE": b"PK\x03\x04",
}
ATTACHMENT_PREFIX = b"JTP_ATTACHMENT "
FAILURES = {
    "HTTP_ASSERTION_FAILED",
    "JSON_ASSERTION_FAILED",
    "REQUEST_TIMEOUT",
    "REQUEST_FAILED",
    "INVALID_RESPONSE_OR_INPUT",
    "SECRET_UNAVAILABLE",
    "UI_ASSERTION_FAILED",
    "LOCATOR_STALE",
}


def docker_client() -> DockerClient:
    return DockerClient(base_url="unix:///var/run/docker.sock", version="auto", timeout=5)


def get_container(client, run_id):
    try:
        container = client.containers.get(f"jaytestpilot-{run_id}")
    except NotFound:
        return None
    if container.labels.get("jaytestpilot.execution_run") != run_id:
        raise DockerException("runner ownership label mismatch")
    return container


def create_container(client, run_id, origin, *, web=False):
    settings = get_settings()
    network_name = targets.network(origin)
    network = client.networks.get(network_name)
    if network.attrs.get("Internal") is not True:
        raise DockerException("dedicated Runner network is not internal")
    return client.containers.create(
        settings.web_runner_image if web else settings.runner_image,
        name=f"jaytestpilot-{run_id}",
        network=network_name,
        labels={"jaytestpilot.execution_run": run_id},
        detach=True,
        stdin_open=True,
        user="10004:10004",
        read_only=True,
        init=True,
        cap_drop=["ALL"],
        security_opt=["no-new-privileges:true"],
        pids_limit=128 if web else 64,
        nano_cpus=1_000_000_000,
        mem_limit="640m" if web else "256m",
        memswap_limit="640m" if web else "256m",
        tmpfs={"/tmp": f"rw,noexec,nosuid,nodev,size={96 if web else 16}m,mode=1777"},
        log_config=LogConfig(
            type="local", config={"max-size": "2m" if web else "1m", "max-file": "1", "compress": "false"}
        ),
        use_config_proxy=False,
    )


def payload(preflight, run_id) -> bytes:
    origin = preflight.ir["base_url"]
    name = targets.credential(origin)
    needs_token = preflight.ir.get("kind") == "api" and any(
        binding["source"] == "secret"
        for step in preflight.ir["steps"]
        for binding in step["inputs"].values()
    )
    token = os.environ.get(name, "") if needs_token and name else ""
    if needs_token and not token:
        raise DockerException("runtime Secret is unavailable")
    encoded = (
        json.dumps(
            {
                "run_id": run_id,
                "sha256": preflight.script_sha256,
                "script": preflight.script,
                "order_token": token,
            }
        )
        + "\n"
    ).encode()
    if len(encoded) > 1_000_000:
        raise DockerException("runner payload exceeds the input limit")
    return encoded


def web_attachments(logs):
    chunks = {kind: [] for kind in WEB_ATTACHMENTS}
    for line in logs.splitlines():
        if not line.startswith(ATTACHMENT_PREFIX):
            continue
        try:
            kind, chunk = line[len(ATTACHMENT_PREFIX) :].split(b" ", 1)
            parts = chunks[kind.decode("ascii")]
        except (ValueError, KeyError):
            continue
        if len(chunk) <= 4096 and len(parts) <= 128:
            parts.append(chunk)
    attachments = {}
    for kind, parts in chunks.items():
        if not parts or len(parts) > 128:
            continue
        try:
            header, *body = parts
            size, checksum = header.split(b" ", 1)
            data = base64.b64decode(b"".join(body), validate=True)
            if (
                len(data) == int(size)
                and data.startswith(WEB_ATTACHMENTS[kind])
                and hashlib.sha256(data).hexdigest().encode() == checksum
            ):
                attachments[kind] = data
        except ValueError:
            continue
    return attachments


def launch(container, data: bytes) -> None:
    channel = container.attach_socket(params={"stdin": 1, "stream": 1})
    try:
        container.start()
        channel._sock.settimeout(5)
        channel._sock.sendall(data)
    finally:
        channel.close()


def step_summaries(logs: bytes, steps: list[dict]) -> list[dict]:
    """Project a fixed schema. Raw stdout, URL arguments and response bodies are discarded."""
    rows = {}
    for line in logs.splitlines():
        if not line.startswith(STEP_PREFIX):
            continue
        try:
            event = json.loads(line[len(STEP_PREFIX) :])
        except (ValueError, UnicodeError):
            continue
        if not isinstance(event, dict):
            continue
        ordinal = event.get("ordinal")
        status = event.get("status")
        if (
            type(ordinal) is not int
            or not 1 <= ordinal <= len(steps)
            or status not in ("RUNNING", "PASSED", "FAILED")
        ):
            continue
        step = steps[ordinal - 1]
        http_status = event.get("http_status")
        assertions = event.get("assertions_passed")
        duration_ms = event.get("duration_ms")
        reason = event.get("reason_code")
        rows[ordinal] = {
            "ordinal": ordinal,
            "key": step["key"],
            "method": step["method"],
            "path": step["path"],
            "status": status,
            "expected_status": step["expected_status"],
            "http_status": http_status
            if type(http_status) is int and 100 <= http_status <= 599
            else None,
            "assertions_total": len(step["assertions"]),
            "assertions_passed": assertions
            if type(assertions) is int and 0 <= assertions <= len(step["assertions"])
            else 0,
            "duration_ms": duration_ms
            if type(duration_ms) is int and 0 <= duration_ms <= 300_000
            else 0,
            "reason_code": reason if isinstance(reason, str) and reason in FAILURES else None,
        }
    return [rows[key] for key in sorted(rows)]
