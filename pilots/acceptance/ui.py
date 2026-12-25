import os
from pathlib import Path

import run as r
from playwright.sync_api import expect, sync_playwright

d = r.d
o = d.out
web = d.read(o / "web.json")
d.write(o / "samples.json", [d.read(o / "order.json"), web[0]])
d.check(d.src, o / "proof")
base = d.endpoint(d.src).split("/api/")[0]
os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path("artifacts/p709/browsers").resolve())
with sync_playwright() as pw:
    browser = pw.chromium.launch()
    c = browser.new_context(base_url=base)
    assert (
        c.request.post(
            "/api/v1/access/session",
            headers={
                "Authorization": "Bearer " + r.credentials("operator"),
                "Sec-Fetch-Site": "same-origin",
            },
        ).status
        == 204
    )
    p = c.new_page()
    p.set_default_timeout(6500)
    c.tracing.start(screenshots=True, snapshots=True)
    try:
        p.goto("/help")
        for name, query in [
            ("postman", "导入 Postman"),
            ("jmeter", "导入 JMeter"),
            ("failure", "排查断言失败"),
        ]:
            p.get_by_label("搜索帮助").fill(query)
            with p.expect_popup() as popup:
                p.locator('a[href="/guide-images/' + name + '.png"]').click()
            img = popup.value
            img.wait_for_function("document.images[0]?.naturalWidth>0")
            img.screenshot(path=o / (name + ".png"))
            img.close()
        p.evaluate("id=>localStorage.setItem('jtp.project',id)", web[0]["project"])
        p.goto("/")
        p.locator(".ctxpicker__btn").last.click()
        expect(p.get_by_role("option")).to_have_count(3)
        p.screenshot(path=o / "env.png")
        for i in range(3):
            if i:
                p.locator(".ctxpicker__btn").last.click()
            p.get_by_role("option").filter(has_text="web" + str(i)).click()
            expect(p.locator(".ctxpicker__btn").last).to_contain_text("web" + str(i))
        for j, item in enumerate(web):
            p.goto("/exec/runs/" + item["run"])
            expect(p.locator(".run-summary")).to_contain_text(item["status"])
            if not j:
                p.get_by_role("button", name="查看失败截图").click()
                p.wait_for_function(
                    "document.querySelector('[role=dialog] img')?.naturalWidth>0"
                )
            p.screenshot(path=o / f"web{j}.png")
        plan = d.read(o / "report.json")
        p.evaluate("id=>localStorage.setItem('jtp.project',id)", plan["project_id"])
        p.goto("/manage/plans?run=" + plan["task_id"])
        panel = p.locator(".plan-report")
        expect(panel).to_contain_text(plan["task_id"])
        expect(panel).to_contain_text("SUCCEEDED")
        panel.screenshot(path=o / "plan.png")
        print("help, environments, web evidence and plan verified")
    finally:
        p.screenshot(path=o / "last.png")
        c.tracing.stop(path=o / "ui.zip")
        c.request.delete(
            "/api/v1/access/session", headers={"Sec-Fetch-Site": "same-origin"}
        )
        browser.close()
