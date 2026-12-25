"""Live P7-02 test. Keep all credentials outside the repository."""

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import sync_playwright


def test_identity():
    root = Path(os.environ["LOCALAPPDATA"]) / "jtp-p702"
    users = {
        u["username"]: u for u in json.loads((root / "realm.json").read_text())["users"]
    }
    tokens = json.loads((root / "actors.private").read_text())
    state = root / "bindings.json"
    ids = json.loads(state.read_text()) if state.exists() else {}
    base = "http://127.0.0.1:18082"
    api = base + "/api/v1"
    ent = "/enterprise"
    batch = "p702-" + uuid4().hex[:10]
    out = Path("artifacts/p702") / batch
    out.mkdir(parents=True)
    print(batch)

    def record(label, status, rid):
        line = {
            "time": datetime.now(UTC).isoformat(),
            "step": label,
            "status": status,
            "request_id": rid,
        }
        with (out / "events.jsonl").open("a") as stream:
            print(json.dumps(line), file=stream)
        print(label, status, flush=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        boot = pw.request.new_context(
            extra_http_headers={"Authorization": "Bearer " + tokens["bootstrap"]}
        )

        def call(ctx, method, path, label, status=200, body=None):
            rid = batch + "-" + label
            res = ctx.fetch(
                api + path,
                method=method,
                data=body,
                max_redirects=0,
                headers={"X-Request-Id": rid, "Sec-Fetch-Site": "same-origin"},
            )
            record(label, res.status, res.headers.get("x-request-id"))
            assert res.headers.get("x-request-id") == rid
            assert res.status in ([status] if isinstance(status, int) else status), (
                label
            )
            return res.json()

        def create(key, ctx, path, payload):
            if key not in ids:
                ids[key] = call(ctx, "POST", path, key, 201, payload)["id"]
                state.write_text(json.dumps(ids))
            return ids[key]

        def login(name, label):
            context = browser.new_context()
            page = context.new_page()
            page.set_default_timeout(12000)
            page.goto(api + "/access/oidc/start")
            assert page.url.startswith("http://127.0.0.1:18081/realms/jtp-lab/")
            assert "code_challenge_method=S256" in page.url
            page.locator("#username").fill(name)
            page.locator("#password").fill(users[name]["credentials"][0]["value"])
            with page.expect_response(
                lambda r: r.url.startswith(api + "/access/oidc/callback")
            ) as event:
                page.locator("#kc-login").click()
            res = event.value
            record(label, res.status, res.headers.get("x-request-id"))
            assert res.status == 303
            page.wait_for_url(base + "/")
            assert call(context.request, "GET", "/access/session", label + "-session")[
                "authenticated"
            ]
            if name == "alpha":
                with page.expect_response(
                    lambda r: r.url.startswith(api + "/access/oidc/callback")
                ) as again:
                    page.goto(api + "/access/oidc/start")
                callback = again.value
                record("silent-sso", callback.status, callback.headers["x-request-id"])
                assert callback.status == 303
            return context.request

        for org in "AB":
            create(org, boot, ent + "/organizations", {"name": "Campus-" + org})
        for name, org in [("alpha", "A"), ("beta", "B"), ("review", "A")]:
            uid = create(
                name,
                boot,
                ent + "/accounts",
                {
                    "actor": name,
                    "kind": "human",
                    "token_sha256": hashlib.sha256(tokens[name].encode()).hexdigest(),
                },
            )
            if "bound-" + name not in ids:
                call(
                    boot,
                    "PUT",
                    f"{ent}/organizations/{ids[org]}/members/{uid}",
                    name + "-member",
                    body={"role": "member" if name == "review" else "admin"},
                )
                call(
                    boot,
                    "PUT",
                    f"{ent}/accounts/{uid}/oidc",
                    name + "-bind",
                    body={"subject": users[name]["id"]},
                )
                ids["bound-" + name] = True
                state.write_text(json.dumps(ids))
        alpha = login("alpha", "alpha-login")
        beta = login("beta", "beta-login")
        a = create(
            "project-A",
            alpha,
            "/projects",
            {"name": "Lab-Campus-A", "organization_id": ids["A"]},
        )
        b = create(
            "project-B",
            beta,
            "/projects",
            {"name": "Lab-Campus-B", "organization_id": ids["B"]},
        )
        pa = "/projects/" + a
        assert call(alpha, "GET", pa, "alpha-own")["organization_id"] == ids["A"]
        assert (
            call(beta, "GET", "/projects/" + b, "beta-own")["organization_id"]
            == ids["B"]
        )
        denial = call(beta, "GET", pa, "beta-denied", 403)
        assert "Lab-Campus-A" not in json.dumps(denial)
        org = ent + "/organizations/" + ids["A"]
        call(
            alpha,
            "PUT",
            org + pa + "/members/" + ids["review"],
            "grant",
            body={"role": "reviewer"},
        )
        review = login("review", "review-login")
        assert call(review, "GET", pa, "review-allowed")["id"] == a
        listing = call(review, "GET", "/projects", "review-list")
        assert listing["total"] == 1 and listing["items"][0]["id"] == a
        call(review, "GET", "/projects/" + b, "review-denied", 403)
        account = ent + "/accounts/" + ids["review"]
        call(boot, "PATCH", account, "disable", body={"enabled": False})
        try:
            call(review, "GET", pa, "old-revoked", [401, 403])
            assert not call(review, "GET", "/access/session", "session-revoked")[
                "authenticated"
            ]
        finally:
            call(boot, "PATCH", account, "enable", body={"enabled": True})
        call(review, "GET", pa, "old-still-revoked", [401, 403])
        fresh = login("review", "review-relogin")
        assert call(fresh, "GET", pa, "restored")["id"] == a
        call(fresh, "GET", "/projects/" + b, "restored-denied", 403)
        records = call(alpha, "GET", org + "/audit", "org-audit")["items"]
        safe = [
            {k: r[k] for k in ("action", "actor", "request_id", "created_at")}
            for r in records
            if (r.get("request_id") or "").startswith(batch)
        ]
        (out / "org.json").write_text(json.dumps(safe, indent=2))
        assert any(r["request_id"] == batch + "-grant" for r in safe)
        rows = call(
            beta, "GET", ent + "/organizations/" + ids["B"] + "/audit", "org-b-audit"
        )["items"]
        other = [
            {k: r[k] for k in ("action", "actor", "request_id", "created_at")}
            for r in rows
            if (r.get("request_id") or "").startswith(batch)
        ]
        (out / "org-b.json").write_text(json.dumps(other, indent=2))
        assert any(
            r["request_id"] == batch + "-beta-denied" and r["action"] == "access.denied"
            for r in other
        )
        assert not any(r["actor"] == "beta" for r in safe)
        assert all(
            any(
                r["request_id"] == batch + "-" + step and r["action"] == "access.denied"
                for r in safe
            )
            for step in ["review-denied", "restored-denied"]
        )
        browser.close()
