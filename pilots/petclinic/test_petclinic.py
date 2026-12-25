"""P7-01, isolated JayTestPilot Web Runner job."""
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect, sync_playwright

WEB = "http://web:18083"
API = "http://rest:9966/petclinic/api/owners"
OUT = Path("/evidence")


@pytest.mark.parametrize("case,last", [("W1", "Coleman"), ("W2", "NobodyPSeven")])
def test_find(case, last):
    allowed = {"/owners/find", f"/owners?lastName={last}", "/owners/6"}
    requests = []

    def guard(route):
        req = route.request
        url = urlsplit(req.url)
        requests.append(req.url)
        if (req.method == "GET" and req.url.startswith(WEB + "/")
                and len(requests) <= 40 and (
                    req.url[len(WEB):] in allowed
                    or url.path.startswith(("/resources/", "/webjars/")))):
            return route.continue_()
        return route.abort()

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(locale="en-US", service_workers="block")
        ctx.route("**/*", guard)
        ctx.tracing.start(screenshots=True, snapshots=True)
        page = ctx.new_page()
        page.set_default_timeout(8000)
        try:
            page.goto(WEB + "/owners/find")
            page.locator("#lastName").fill(last)
            page.locator("#search-owner-form button").click()
            if case == "W1":
                expect(page.locator("b").filter(has_text="Jean Coleman")).to_be_visible()
                for pet, visit in [
                    ("Samantha", "wrong-visit" if os.getenv("P7_FAULT") == "1" else "spayed"),
                    ("Max", "neutered"),
                ]:
                    row = page.locator("tr").filter(has=page.get_by_text(pet, exact=True))
                    expect(row.get_by_text(visit, exact=True)).to_be_visible()
            else:
                expect(page.locator("#search-owner-form p")).to_have_text("has not been found")
        except Exception as exc:
            (OUT / f"{case}.error").write_text(str(exc))
            raise
        finally:
            (OUT / f"{case}.txt").write_text(page.locator("body").inner_text() + "\n" +
                                            "\n".join(requests))
            page.screenshot(path=OUT / f"{case}.png", full_page=True)
            ctx.tracing.stop(path=OUT / f"{case}.zip")
            browser.close()


@pytest.mark.parametrize("case", ["R1", "R2"])
def test_owners(case):
    with sync_playwright() as pw:
        client = pw.request.new_context()
        for suffix in (["", "/1"] if case == "R1" else ["/999999"]):
            res = client.get(API + suffix, max_redirects=0, timeout=8000)
            path = OUT / (case + suffix.replace("/", "-") + ".txt")
            path.write_bytes(f"GET {res.url} {res.status}\n".encode() + res.body())
            if case == "R2":
                assert res.status == 404
            else:
                assert res.status == 200
                data = res.json()
                owner = data if suffix else next(o for o in data if o["id"] == 1)
                assert (owner["id"], owner["firstName"], owner["lastName"]) == (
                    1, "George", "Franklin"
                )
        client.dispose()

