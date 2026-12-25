import sys
import time
from pathlib import Path

import run as r

d = r.d
p = d.read(d.out / "prepare.json")["projects"][0]
ctx = {"project_id": p}
base = d.endpoint(d.src)


def call(role, path, body=None):
    h = {"Authorization": "Bearer " + r.credentials(role)}
    resp = d.requests.request(
        "POST" if body else "GET",
        base + path,
        json=body,
        params=None if body else ctx,
        headers=h,
        timeout=20,
    )
    if not resp.ok:
        raise RuntimeError(path, resp.status_code, resp.text[:250])
    return resp


def native(k):
    fix = Path("tests/fixtures/phase5")
    env = call(
        "source",
        "/projects/" + p + "/environments",
        {
            "name": k + str(time.time_ns()),
            "base_url": "http://sut-a:8001",
            "allow_dynamic_actions": True,
        },
    ).json()["id"]
    text = (
        (fix / ("pass.jmx" if k == "jmeter" else "pass.postman_collection.json"))
        .read_text()
        .replace("127.0.0.1", "sut-a")
        .replace("18975", "8001")
    )
    data = {
        **ctx,
        "environment_id": env,
        "kind": k,
        "source": text,
        "csv": (fix / "items.csv").read_text(),
        "environment": (fix / "environment.json")
        .read_text()
        .replace("127.0.0.1:18975", "sut-a:8001")
        if k == "postman"
        else "",
    }
    path = "/compatibility-runs"
    pre = call("operator", path + "/preflight", data).json()
    d.write(d.out / (k + "-pre.json"), pre)
    row = call("operator", path + "/import", data).json()
    path += "/" + row["run_id"]
    call("reviewer", path + "/approve", {**ctx, "digest": row["digest"]})
    call("operator", path + "/start", ctx)
    for _ in range(120):
        row = call("operator", path).json()
        if row["state"] not in ["QUEUED", "RUNNING"]:
            break
        time.sleep(0.5)
    print(row["run_id"], row["state"], flush=True)
    d.write(
        d.out / (k + ".json"),
        {
            a: row.get(a)
            for a in ["run_id", "state", "digest", "cleanup", "evidence", "reason_code"]
        },
    )
    for name, sha in row["evidence"]["attachments"].items():
        raw = call("operator", path + "/attachments/" + name).content
        assert d.digest(raw) == sha
        (d.out / (k + "-" + name)).write_bytes(raw)
    assert row["state"] == "SUCCEEDED"


if __name__ == "__main__":
    native(sys.argv[2])
