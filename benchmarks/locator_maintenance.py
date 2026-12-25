"""Seed and verify the two Locator maintenance scenarios in the isolated Compose fixture."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import httpx

V1 = "/api/v1"
TERMINAL = {"SUCCEEDED", "FAILED", "TIMEOUT", "CANCELLED"}


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def seed(client):
    from tests.integration.test_flow_preflight import _project
    from tests.integration.test_plan_runs import _web_cases

    project = _project(client, lambda name: f"locator-{name}-{uuid4().hex[:8]}")
    (_, cart), (_, login) = _web_cases(client, project)
    return {"project": project, "cart": cart["artifact_id"], "login": login["artifact_id"]}


class Acceptance:
    def __init__(self, client, config, output, mode):
        self.client = client
        self.config = config
        self.output = output
        self.mode_file = mode
        self.scope = {"project_id": config["project"]}
        self.results = {}

    def mode(self, value):
        self.mode_file.write_text(value + "\n", encoding="utf-8")

    def get(self, endpoint):
        response = self.client.get(f"{V1}/{endpoint}", params=self.scope)
        response.raise_for_status()
        return response.json()

    def post(self, endpoint, payload, expected, *, key=None):
        response = self.client.post(f"{V1}/{endpoint}", params=self.scope, json=payload,
                                    headers={"Idempotency-Key": key} if key else {})
        assert response.status_code == expected, (endpoint, response.status_code, response.text)
        return response.json()

    def done(self, endpoint):
        deadline = monotonic() + 80
        while monotonic() < deadline:
            item = self.get(endpoint)
            if item["status"] in TERMINAL:
                return item
            sleep(0.4)
        raise AssertionError(f"Did not finish: {endpoint}")

    def record(self, name, item):
        self.results[name] = item
        write(self.output / "results.json", self.results)
        print(name, item.get("status"), item.get("reason_code") or (item.get("locator_result") or {}).get("status"),
              flush=True)
        return item

    def download(self, name, run):
        for attachment in run.get("attachments", []):
            content = self.client.get(f"{V1}/test-runs/{run['run_id']}/attachments/{attachment['id']}",
                                      params=self.scope)
            content.raise_for_status()
            assert sha256(content.content).hexdigest() == attachment["sha256"]
            suffix = "png" if attachment["kind"] == "SCREENSHOT" else "zip"
            (self.output / f"{name}.{suffix}").write_bytes(content.content)

    def check(self, name, script, target, expected, baseline=None, **configuration):
        fresh = self.post(f"web-scripts/{script}/locator-checks",
                          {"target": target, "baseline_id": baseline, **configuration}, 202)
        item = self.record(name, self.done(f"page-snapshots/{fresh['id']}"))
        assert item["status"] == "SUCCEEDED", item
        assert item["locator_result"]["status"] == expected, item["locator_result"]
        run = self.get(f"test-runs/{item['run_ids'][0]}")
        assert any(a["kind"] == "SCREENSHOT" for a in run["attachments"]), run
        self.download(name, run)
        return item

    def repair(self, name, script, check, *, candidate="role", code=201):
        item = self.post(f"web-scripts/{script}/locator-repairs",
                         {"confirmed": True, "check_id": check, "candidate": candidate}, code)
        if code == 201:
            assert item["approval_status"] == "PENDING_REVIEW"
            self.record(name, item)
        return item

    def approve(self, artifact):
        script = artifact["id"]
        self.post(f"web-scripts/{script}/review", {"decision": "APPROVE", "digest": "0" * 64}, 409)
        approved = self.post(f"web-scripts/{script}/review",
                             {"decision": "APPROVE", "digest": artifact["digest"]}, 200)
        assert approved["approval_status"] == "APPROVED"

    def run(self, name, artifact, expected, *, reason=None):
        accepted = self.post(f"web-scripts/{artifact['id']}/runs",
                             {"digest": artifact["digest"]}, 202, key=uuid4().hex)
        task = self.done(f"tasks/{accepted['task_id']}")
        run = self.record(name, self.get(f"test-runs/{task['run_ids'][0]}"))
        assert run["status"] == expected and run["reason_code"] == reason, run
        self.download(name, run)
        return run

    def verify(self):
        login, cart = (self.get(f"web-scripts/{self.config[name]}") for name in ("login", "cart"))
        self.mode("original")
        original = self.run("original-login-run", login, "SUCCEEDED")
        login_base = self.check("login-before", login["id"], "submit", "HEALTHY")
        cart_base = self.check("cart-before", cart["id"], "add", "HEALTHY")

        self.mode("login-renamed")
        moved = self.check("login-renamed", login["id"], "submit", "REPAIRABLE", login_base["id"])
        assert moved["locator_result"]["previous"]["count"] == 0
        draft = self.repair("login-first-draft", login["id"], moved["id"])
        assert self.post(f"web-scripts/{login['id']}/locator-repairs",
                         {"confirmed": True, "check_id": moved["id"], "candidate": "role"}, 201)["id"] == draft["id"]
        self.post(f"web-scripts/{draft['id']}/runs",
                  {"digest": draft["digest"]}, 409, key=uuid4().hex)
        self.approve(draft)

        self.mode("login-drift")
        stale = self.run("stale-after-approval", draft, "FAILED", reason="LOCATOR_STALE")
        assert [step["key"] for step in stale["steps"]] == ["locator_guard"]
        assert {a["kind"] for a in stale["attachments"]} == {"SCREENSHOT", "PLAYWRIGHT_TRACE"}
        refreshed = self.check("login-recheck", draft["id"], "submit", "REPAIRABLE")
        assert refreshed["locator_result"]["previous"]["verified"], refreshed
        updated = self.repair("login-final-script", draft["id"], refreshed["id"])
        self.approve(updated)
        run = self.run("login-repaired-run", updated, "SUCCEEDED")
        assert run["steps"][-1]["key"] == "rejected" and run["steps"][-1]["assertions_passed"] == 1
        assert run["case_version_id"] == original["case_version_id"]
        assert run["locator_repair"]["source_script_id"] == draft["id"]

        self.mode("login-ambiguous")
        ambiguous = self.check("login-ambiguous", updated["id"], "submit", "BLOCKED")
        assert ambiguous["locator_result"]["control_count"] == 2
        self.repair("blocked", updated["id"], ambiguous["id"], code=409)

        self.mode("add-wrong")
        wrong = self.check("cart-wrong-control", cart["id"], "add", "REPAIRABLE", cart_base["id"])
        assert wrong["locator_result"]["previous"] == {"count": 1, "verified": False}
        self.repair("unverified", cart["id"], wrong["id"], candidate="id", code=400)

        self.mode("add-renamed")
        renamed = self.check("cart-renamed", cart["id"], "add", "REPAIRABLE", cart_base["id"])
        assert renamed["locator_result"]["previous"]["count"] == 0
        patched = self.repair("cart-final-script", cart["id"], renamed["id"])
        assert patched["ir"]["data"] == cart["ir"]["data"]
        self.approve(patched)
        result = self.run("cart-repaired-run", patched, "SUCCEEDED")
        assert [step["key"] for step in result["steps"]][-2:] == ["add", "cart"]
        assert result["steps"][-1]["assertions_passed"] == 1
        assert result["locator_repair"]["baseline_id"] == cart_base["id"]
        assert self.get(f"web-scripts/{login['id']}")["script_sha256"] == login["script_sha256"]
        assert self.get(f"test-runs/{original['run_id']}") == original


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("seed", "verify"))
    parser.add_argument("--api", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--mode", type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    with httpx.Client(base_url=args.api, trust_env=False, timeout=25) as client:
        seed_file = args.output / "seed.json"
        if args.action == "seed":
            write(seed_file, seed(client))
        else:
            if args.mode is None:
                parser.error("verify requires --mode")
            acceptance = Acceptance(client, json.loads(seed_file.read_text(encoding="utf-8-sig")),
                                    args.output, args.mode)
            try:
                acceptance.verify()
            finally:
                acceptance.mode("original")


if __name__ == "__main__":
    main()
