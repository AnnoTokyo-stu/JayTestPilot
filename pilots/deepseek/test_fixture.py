import hashlib
import json
from pathlib import Path
from uuid import uuid4


def test_fixture():
    from lab import call, state

    batch = "p703-" + uuid4().hex[:10]
    out = Path("artifacts/p703") / batch
    out.mkdir()
    print(batch, flush=True)

    def invoke(name, text, level="L0", project="fixture", replay=False):
        key = batch + "-" + name
        rid = key + ("-replay" if replay else "")
        body = {
            "project_id": state[project],
            "task_id": state[project + "task"],
            "text": text,
            "data_level": level,
            "confirm_model_call": True,
        }
        res = call(
            "POST",
            "/model-executions",
            body,
            **{"Idempotency-Key": key, "X-Request-Id": rid},
        )
        info = res.json()
        print(rid, res.status_code, info.get("status"), flush=True)
        assert res.headers["X-Request-Id"] == rid
        with (out / "requests.jsonl").open("a") as f:
            print(
                json.dumps(
                    {
                        "request": rid,
                        "http": res.status_code,
                        "level": level,
                        "project": project,
                        "sha256": hashlib.sha256(res.request.body).hexdigest(),
                        "result": info if res.ok else "denied",
                    }
                ),
                file=f,
            )
        return res.status_code, info

    for project in ["fixture", "live"]:
        for case, level, text in [
            ("restricted", "L3", "synthetic restricted"),
            ("internal", "L2", "internal"),
            ("credential", "L0", "password=synthetic-placeholder"),
        ]:
            assert invoke(project + "-" + case, text, level, project)[0] == 400
    for mode in ["success", "missing", "bad-count", "empty", "invalid", "timeout"]:
        status, result = invoke(mode, mode)
        assert status == 200 and not result["replay"]
        repeat = invoke(mode, mode, replay=True)[1]
        assert (
            repeat["replay"]
            and repeat["id"] == result["id"]
            and repeat["attempts"] == result["attempts"]
        )
        assert len(result["attempts"]) == 1
        if mode == "success":
            assert result["answer"] == "fixture OK"
            success = result
        else:
            assert (
                result["status"] == "FAILED" and result["usage_status"] == "UNCONFIRMED"
            )
            if mode in {"invalid", "timeout"}:
                assert (
                    result["attempts"][0]["reason"]
                    == {"invalid": "INVALID_JSON", "timeout": "TIMEOUT"}[mode]
                )
    pid = state["fixture"]
    rows = call("GET", f"/model-calls?project_id={pid}").json()["items"]
    row = next(r for r in rows if r["id"] == success["usage_id"])
    assert row["estimate"]["amount"] == "0.00014080"
    bill = {
        "kind": "FIXTURE",
        "receipt_line": batch,
        "amount": "0.00014080",
        "currency": "CNY",
        "confirmed": True,
        "evidence_sha256": hashlib.sha256(json.dumps(row).encode()).hexdigest(),
    }
    response = call(
        "POST",
        f"/model-calls/{row['id']}/bill?project_id={pid}",
        bill,
        **{"X-Request-Id": batch + "-bill"},
    )
    assert response.status_code == 200
    (out / "fixture-bill.json").write_text(json.dumps(response.json(), indent=2))
    audit = call("GET", "/enterprise/organizations/" + state["org"] + "/audit").json()[
        "items"
    ]
    safe = [
        {k: r[k] for k in ("request_id", "actor", "action", "created_at")}
        for r in audit
        if (r.get("request_id") or "").startswith(batch)
    ]
    (out / "audit.json").write_text(json.dumps(safe, indent=2))
    for action, count in {
        "model.denied": 6,
        "model.invoke": 6,
        "model.unconfirmed": 5,
        "model_cost.reconcile": 1,
    }.items():
        assert sum(r["action"] == action for r in safe) == count
