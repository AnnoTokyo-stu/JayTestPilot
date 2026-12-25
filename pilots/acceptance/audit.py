import json
import subprocess

import run as r

d = r.d
o = d.out
a = d.read(o / "order.json")
p = a["order"]["project_id"]
s = d.login(d.src)


def get(path):
    return d.fetch(s, "GET", d.endpoint(d.src) + path, params={"project_id": p}).json()


pre = get("/preflight-runs/" + a["order"]["preflight_id"])
assert pre["status"] == "PASSED" and pre["digest"] == a["order"]["digest"]
logs = {}
for role in ["operator", "reviewer", "viewer"]:
    info = d.requests.get(
        d.endpoint(d.src) + "/access/session",
        headers={"Authorization": "Bearer " + r.credentials(role)},
        timeout=10,
    ).json()
    logs[role] = {k: info.get(k) for k in ("actor", "role", "authenticated")}
images = {}
for name in [
    "jtp-p710-dashboard",
    "jtp-p703-api",
    "jtp-p703-tests",
    "jaytestpilot-jmeter:p6",
    "jaytestpilot-postman:p623-389c22a28d",
]:
    images[name] = (
        d.run("image", "inspect", "--format", "{{.Id}}", name, stdout=subprocess.PIPE)
        .stdout.decode()
        .strip()
    )
record = {
    "images": images,
    "roles": logs,
    "specs": get("/api-specs")["total"],
    "preflight": {
        k: pre.get(k)
        for k in ("id", "digest", "flow_id", "status", "approval_status", "approval")
    },
}
d.write(o / "audit.json", record)
print(json.dumps(logs))
