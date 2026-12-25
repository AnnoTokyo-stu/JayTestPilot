"""JMeter 5.6.3 scheduled plans and bounded native lifecycle."""

import csv
import io
from pathlib import Path

import pytest

from app.core.errors import ValidationFailed
from app.native_inputs import LOCAL, NativeInput, plan, rows_of
from tests.conftest import wait_until
from tests.integration.test_web_assets import V1, _expect

FIX = Path(__file__).parents[1] / "fixtures"
SOURCE = (FIX / "phase6/scheduled.jmx").read_text()
CSV = (FIX / "phase5/items.csv").read_text()
BASE = V1 + "/compatibility-runs"


def test_jmeter_group_scope():
    data = NativeInput(project_id="p", environment_id="e", kind="jmeter", source=SOURCE, csv=CSV)
    for value in ("${sku}", "${bad-key}"):
        text = SOURCE.replace("${__threadNum}", value)
        with pytest.raises(ValidationFailed):
            plan(data.model_copy(update={"source": text}), rows_of(CSV), LOCAL)
    for text in (SOURCE, (FIX / "phase5/pass.jmx").read_text()):
        legacy = text.replace('<boolProp name="LoopController.continue_forever">false</boolProp>', "")
        entries, payload = plan(data.model_copy(update={"source": legacy}), rows_of(CSV), LOCAL)
        assert payload["source"].count("LoopController.continue_forever") == len(entries[0]["groups"])


def test_jmeter_limits():
    data = NativeInput(project_id="p", environment_id="e", kind="jmeter", source=SOURCE, csv=CSV)
    for old, new in [("ConstantTimer", "UnknownPlugin"), ("__threadNum", "__time"),
                     ("prev.getResponseCode()", "other()"), (">15<", ">70<"),
                     ("num_threads\">1", "num_threads\">5"), ("loops\">2", "loops\">201")]:
        assert old in SOURCE
        with pytest.raises(ValidationFailed):
            plan(data.model_copy(update={"source": SOURCE.replace(old, new)}), rows_of(CSV), LOCAL)


@pytest.mark.requires_worker
@pytest.mark.parametrize("mode", ["pass", "fail", "cancel", "timeout"])
def test_jmeter_schedule(live_api, unique, mode):
    def post(path, body, status=200):
        return _expect(live_api.post(path, json=body), status)

    project = post(V1 + "/projects", {"name": unique("schedule")}, 201)["id"]
    ctx = {"project_id": project}
    env = post(f"{V1}/projects/{project}/environments", {
        "name": unique("items"), "base_url": "http://sut-a:8001",
    }, 201)["id"]
    source = SOURCE.replace('name="expected">200', 'name="expected">201', 1) if mode == "fail" else SOURCE
    data = dict(ctx, environment_id=env, kind="jmeter", source=source, csv=CSV,
                timeout=1 if mode == "timeout" else 45)
    entry = post(BASE + "/preflight", data)["entries"][0]
    assert entry["status"] == "READY", entry
    assert entry["samples"] == 3 and len(entry["groups"]) == 2
    row = post(BASE + "/import", data, 201)
    path = BASE + "/" + row["run_id"]
    post(path + "/approve", dict(ctx, digest=row["digest"]))
    changed = post(BASE + "/import", dict(data, source=source.replace(">15<", ">14<")), 201)
    post(BASE + "/" + changed["run_id"] + "/approve", dict(ctx, digest=row["digest"]), 409)
    post(path + "/start", ctx, 202)

    def read():
        return _expect(live_api.get(path, params=ctx), 200)

    if mode == "cancel":
        assert wait_until(lambda: read()["state"] == "RUNNING")
        post(path + "/cancel", ctx)
    assert wait_until(lambda: read()["state"] not in {"RUNNING", "QUEUED"}, timeout=60)
    final = read()
    expected = {"pass": "SUCCEEDED", "fail": "FAILED", "timeout": "TIMEOUT", "cancel": "CANCELLED"}
    assert final["cleanup"] == "CLEAN" and final["state"] == expected[mode], final
    if mode in ("timeout", "cancel"):
        return
    report = live_api.get(path + "/attachments/report", params=ctx).json()
    samples = list(csv.DictReader(io.StringIO(live_api.get(path + "/attachments/jtl", params=ctx).text)))
    assert len(samples) == report["samples"] == 3
    assert all(s["responseCode"] == "200" for s in samples)
    failures = sum(s["success"] == "false" for s in samples)
    assert report["failed"] == failures == (2 if mode == "fail" else 0)
    assert report["error_rate"] == failures / 3
    times = sorted(int(s["elapsed"]) for s in samples)
    span = max(int(s["timeStamp"]) + int(s["elapsed"]) for s in samples) - min(int(s["timeStamp"]) for s in samples)
    assert report["requests_per_second"] == round(3000 / max(1, span), 3)
    assert [report[k] for k in ("p50_ms", "p95_ms", "p99_ms")] == [times[1], times[2], times[2]]
    print("JTL", mode, report, flush=True)
