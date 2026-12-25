"""One public PetClinic request. Never execute the returned text."""

import hashlib
import json
import os
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from lab import HOST, MODEL, ROOT, SOURCE, call, session, state

PROMPT = (
    "仅根据公开 Spring PetClinic Find Owners，输出两条中文姓氏搜索边界测试。"
    "用 JSON 数组，每项仅含 input、expected、evidence 三个字符串字段。"
    "覆盖空姓氏与不存在的姓氏，不生成脚本或真实个人信息。"
)
KEY = "p703-public-petclinic-v1"


def provider(path):
    key = json.loads(os.environ.get("JayTestPilot_MODEL_SECRETS", "{}")).get(
        "JTP_MODEL_P7"
    )
    if not key:
        raise RuntimeError("JTP_MODEL_P7 missing")
    res = session.get(
        HOST + path,
        headers={"Authorization": "Bearer " + key},
        timeout=15,
        allow_redirects=False,
    )
    if res.status_code != 200:
        raise RuntimeError(f"DeepSeek preflight HTTP {res.status_code}")
    return res.json()


def balance():
    data = provider("/user/balance")
    return {i["currency"]: i["total_balance"] for i in data["balance_infos"]}


def run():
    if MODEL not in {m["id"] for m in provider("/models")["data"]}:
        raise RuntimeError("Model unavailable")
    before = balance()
    if not any(Decimal(v) > 0 for v in before.values()):
        raise RuntimeError("No positive balance")
    private = ROOT / (KEY + ".json")
    with private.open("x") as f:
        json.dump({"before": before}, f)
    project = state["live"]
    out = Path("artifacts/p703") / KEY
    out.mkdir(parents=True)
    report = {
        "at": datetime.now(UTC).isoformat(),
        "model": MODEL,
        "request_id": KEY,
        "status": "UNCONFIRMED",
        "price_source": SOURCE,
    }
    try:
        body = {
            "project_id": project,
            "task_id": state["livetask"],
            "text": PROMPT,
            "data_level": "L0",
            "confirm_model_call": True,
        }
        res = call(
            "POST",
            "/model-executions",
            body,
            **{"Idempotency-Key": KEY, "X-Request-Id": KEY},
        )
        report["sha256"] = hashlib.sha256(res.request.body).hexdigest()
        report["http"] = res.status_code
        res.raise_for_status()
        result = res.json()
        answer = result.pop("answer", None)
        report["result"] = result
        if result["status"] != "SUCCEEDED" or result["replay"]:
            raise RuntimeError("Unconfirmed, no retry")
        (out / "answer.txt").write_text(answer, encoding="utf-8")
        calls = call("GET", f"/model-calls?project_id={project}").json()["items"]
        usage = next(r for r in calls if r["id"] == result["usage_id"])["usage"]
        report["usage"] = usage
        amount = (
            usage["cached_input"] * Decimal("0.02")
            + usage["uncached_input"]
            + usage["output"] * 4
        ) / 1_000_000
        report["estimate_cny"] = {"off_peak": str(amount), "peak": str(amount * 2)}
        report["status"] = "GENERATED_BILL_UNCONFIRMED"
    finally:
        (out / "report.json").write_text(json.dumps(report, indent=2))
        rows = call(
            "GET", "/enterprise/organizations/" + state["org"] + "/audit"
        ).json()["items"]
        report["audit"] = [
            {k: r[k] for k in ("request_id", "action", "created_at")}
            for r in rows
            if r.get("request_id") == KEY
        ]
        (out / "report.json").write_text(json.dumps(report, indent=2))
        after = balance()
        private.write_text(json.dumps({"before": before, "after": after}))
        report["window_delta"] = {
            c: str(Decimal(v) - Decimal(after[c]))
            for c, v in before.items()
            if c in after
        }
        (out / "report.json").write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    run()
