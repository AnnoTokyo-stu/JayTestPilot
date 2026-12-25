"""Offline checks on the two recorded batches, not a substitute for the author."""

import csv
import hashlib
import json
from pathlib import Path

import pytest

root = Path("artifacts/p710")


@pytest.mark.parametrize("n", [1, 2])
@pytest.mark.parametrize("case", range(1, 21))
def test_record(n, case):
    o = root / f"clean0{n}"
    if not o.exists():
        pytest.skip("local acceptance archive required")

    def read(key):
        return json.loads((o / key).read_text(encoding="utf-8"))

    def image(key):
        return (o / key).read_bytes().startswith(b"\x89PNG")

    a = read("audit.json")
    w = read("web.json")
    sdk = read("sdk.json")
    proof = read("proof/checks.json")
    if case == 1:
        assert (
            read("source-blank.json")["public_relations"] == 0 and len(a["images"]) == 5
        )
    elif case == 2:
        assert all(i.startswith("sha256:") for i in a["images"].values())
    elif case == 3:
        assert (
            read("ready.json")
            == {"ready": True, "checks": {"postgres": "ok", "redis": "ok"}}
            and read("order.json")["status"] == "SUCCEEDED"
        )
    elif case == 4:
        assert all(image(k + ".png") for k in ("postman", "jmeter", "failure"))
    elif case == 5:
        assert len(set(read("prepare.json")["envs"])) == 3 and image("env.png")
    elif case == 6:
        log = (root / f"sso{n}.log").read_text(encoding="utf-8")
        assert all(
            k in log
            for k in [
                "alpha-login 303",
                "beta-login 303",
                "beta-denied 403",
                "restored 200",
                "1 passed",
            ]
        )
    elif case == 7:
        assert "list_projects" in sdk["tools"] and "list_projects" in (
            o / "list.json"
        ).read_text(encoding="utf-8")
        assert all(
            p in (o / "projects.json").read_text(encoding="utf-8")
            for p in sdk["projects"]
        )
    elif case == 8:
        assert (
            a["specs"]
            and a["preflight"]["status"] == "PASSED"
            and a["preflight"]["flow_id"]
        )
    elif case == 9:
        assert (
            proof["approved"] == "APPROVED"
            and proof["runs"][0]["steps"] == ["PASSED"] * 7
        )
        assert all(a["roles"][k]["actor"] == k for k in ["operator", "reviewer"])
    elif case == 10:
        assert (
            w[0]["doc"] == w[1]["doc"]
            and w[0]["requirement"] == w[1]["requirement"]
            and w[0]["case"] != w[1]["case"]
        )
    elif case == 11:
        assert all(
            x["verified"] and x["snapshot"] and len(x["digest"]) == 64 for x in w
        )
    elif case == 12:
        assert "4 passed" in (root / f"pet{n}.log").read_text(encoding="utf-8")
    elif case == 13:
        assert all(
            row[:3] == [x["run"], x["task"], x["status"]] and row[3]["id"]
            for row, x in zip(sdk["runs"], w, strict=True)
        )
    elif case == 14:
        assert (
            read("report.json")["task_id"] == read("wire.json")["started"]["task_id"]
            and read("report.json")["status"] == "SUCCEEDED"
            and image("plan.png")
            and sdk["denied"]["error"]["code"] == "PERMISSION_DENIED"
        )
    elif case == 15:
        steps = read("postman-report")["steps"]
        checks = [c["passed"] for x in steps for c in x["assertions"]]
        assert (
            len(steps) == 4
            and checks == [True] * 6
            and {x["iteration"] for x in steps} == {0, 1}
        )
    elif case == 16:
        rows = list(
            csv.DictReader((o / "jmeter-jtl").read_text(encoding="utf-8").splitlines())
        )
        assert len(rows) == 2 and all(
            x["success"] == "true" and x["responseCode"] == "200" for x in rows
        )
    elif case == 17:
        assert (
            w[0]["reason"] == "UI_ASSERTION_FAILED"
            and image("proof/failure.png")
            and image("web0.png")
        )
    elif case == 18:
        assert (
            w[1]["status"] == "SUCCEEDED"
            and w[0]["run"] != w[1]["run"]
            and w[0]["digest"] != w[1]["digest"]
        )
    elif case == 19:
        for item in proof["attachments"]:
            assert (
                hashlib.sha256((o / "proof" / item["file"]).read_bytes()).hexdigest()
                == item["sha256"]
            )
        assert all(
            read(k + ".json")["cleanup"] == "CLEAN" for k in ["postman", "jmeter"]
        )
    else:
        pytest.skip("author retrospective required")
