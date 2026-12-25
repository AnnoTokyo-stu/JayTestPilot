import hashlib
import json
import os
import secrets
from pathlib import Path

import requests

ROOT = Path(os.environ["LOCALAPPDATA"]) / "jtp-p703"
API = "http://127.0.0.1:18084/api/v1"
HOST = "https://api.deepseek.com"
MODEL = "deepseek-flash"
SOURCE = "https://api-docs.deepseek.com/zh-cn/quick_start/pricing/"
STATE = ROOT / "state.json"
state = (
    json.loads(STATE.read_text())
    if STATE.exists()
    else {"token": secrets.token_hex(32)}
)
session = requests.Session()
session.trust_env = False


def call(method, path, body=None, admin=False, **headers):
    token = (ROOT / "bootstrap").read_text().strip() if admin else state["token"]
    res = session.request(
        method,
        API + path,
        json=body,
        timeout=35,
        allow_redirects=False,
        headers={"Authorization": "Bearer " + token, **headers},
    )
    return res


def setup():
    def ensure(name, method, path, body, admin=True, field="id", **headers):
        if name not in state:
            res = call(method, path, body, admin, **headers)
            print(name, res.status_code)
            res.raise_for_status()
            state[name] = res.json()[field]
            STATE.write_text(json.dumps(state))

    ensure("org", "POST", "/enterprise/organizations", {"name": "P703"})
    ensure(
        "account",
        "POST",
        "/enterprise/accounts",
        {
            "actor": "pilot703",
            "kind": "human",
            "token_sha256": hashlib.sha256(state["token"].encode()).hexdigest(),
        },
    )
    org = state["org"]
    res = call(
        "PUT",
        f"/enterprise/organizations/{org}/members/" + state["account"],
        {"role": "admin"},
        True,
    )
    res.raise_for_status()
    routes = {}
    for mode in ["fixture", "live"]:
        live = mode == "live"
        ensure(
            mode,
            "POST",
            "/projects",
            {"name": "P703-" + mode, "organization_id": org},
            False,
        )
        project = state[mode]
        ensure(
            mode + "env",
            "POST",
            f"/projects/{project}/environments",
            {"name": "lab", "base_url": "http://sut-a:8001"},
            False,
        )
        ensure(
            mode + "task",
            "POST",
            "/tasks",
            {
                "project_id": project,
                "environment_id": state[mode + "env"],
                "task_type": "noop_probe",
            },
            False,
            "task_id",
            **{"Idempotency-Key": "p703-task-" + mode},
        )
        target = {
            "kind": "gateway",
            "protocol": "deepseek",
            "model": MODEL,
            "base_url": HOST if live else "http://127.0.0.1:18703",
        }
        if live:
            target["credential_ref"] = "env:JTP_MODEL_P7"
        else:
            target["rate"] = {
                "currency": "CNY",
                "cached_per_million": "0.02",
                "uncached_per_million": "1",
                "output_per_million": "4",
                "source": "FIXTURE off-peak " + SOURCE,
            }
        routes[project] = {"primary": target, "daily_requests": 1 if live else 30}
    env = ROOT / "lab.env"
    lines = [
        s
        for s in env.read_text().splitlines()
        if not s.startswith("JayTestPilot_MODEL_ROUTES=")
    ]
    env.write_text(
        "\n".join(lines) + "\nJayTestPilot_MODEL_ROUTES='" + json.dumps(routes) + "'\n"
    )


if __name__ == "__main__":
    setup()
