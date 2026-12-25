"""P7-09. Run from the repository root with P709_BUILD and a fresh P709_RUN."""

import gzip
import hashlib
import json
import os
import re
import statistics
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Error, expect, sync_playwright

BASE = Path("artifacts/p709")
BUILD = os.getenv("P709_BUILD", "after")
DIST = BASE / (BUILD + "-dist")
OUT = BASE / os.getenv("P709_RUN", "local")
BEFORE = BUILD == "before"
SIZES = [(1440, 900), (1280, 800), (1024, 768), (390, 844)]
PROJECT = "proj_demo"
ENV = "env_local"
RUN = "/exec/runs/run_cart"
PLAN = "/manage/plans?run=planrun_mix"
TASK_TYPES = ["web_case_run", "api_business_flow_run", "web_snapshot", "plan_run"]
STEPS = ["注册合成账号", "登录", "搜索商品", "加入购物车", "核对购物车数量"]


def page_of(items):
    return {"items": items, "page": 1, "page_size": 100, "total": len(items)}


def run_data(key, count, failure=False):
    steps = []
    for i in range(count):
        failed = failure and i == count - 1
        steps.append(
            {
                "step_id": f"s{i}",
                "ordinal": i + 1,
                "key": STEPS[i] if failure else f"步骤 {i + 1}",
                "method": "UI",
                "path": "/cart",
                "status": "FAILED" if failed else "PASSED",
                "expected_status": None,
                "http_status": None,
                "assertions_total": int(failed),
                "assertions_passed": 0,
                "duration_ms": [200, 1400, 600, 400, 5000][i % 5],
            }
        )
    return {
        "run_id": f"run_{key}",
        "task_id": f"task_{key}",
        "project_id": PROJECT,
        "steps": steps,
        "status": "FAILED" if failure else "SUCCEEDED",
        "attempt": 1,
        "exit_code": int(failure),
        "reason_code": "UI_ASSERTION_FAILED" if failure else None,
        "cleanup_status": "CLEANED",
        "evidence_status": "COMPLETE",
        "side_effects": "NONE",
        "evidence": {"id": f"ev_{key}", "kind": "JSON", "sha256": "a" * 64},
        "attachments": [
            {"id": "screen", "kind": "SCREENSHOT"},
            {"id": "trace", "kind": "PLAYWRIGHT_TRACE"},
        ]
        if failure
        else [],
    }


def frozen():
    tasks = []
    for i, status in enumerate(
        [
            "FAILED",
            "SUCCEEDED",
            "SUCCEEDED",
            "PENDING_APPROVAL",
            "RUNNING",
            "PENDING_APPROVAL",
        ]
        + ["SUCCEEDED"] * 6
    ):
        key = "cart" if i == 0 else str(i)
        tasks.append(
            {
                "task_id": "task_" + key,
                "project_id": PROJECT,
                "environment_id": ENV,
                "status": status,
                "task_type": TASK_TYPES[i % 4],
                "requires_approval": status == "PENDING_APPROVAL",
                "reason_code": "UI_ASSERTION_FAILED" if i == 0 else None,
                "run_ids": ["run_old", "run_cart"] if i == 0 else [],
                "updated_at": f"2026-12-01T13:{59 - i}:00+08:00",
            }
        )
    data = {
        "/access/session": {"mode": "local", "authenticated": True, "role": "admin"},
        "/projects": page_of(
            [{"id": PROJECT, "name": "合成订单与购物车", "status": "ACTIVE"}]
        ),
        "/projects/" + PROJECT + "/environments": page_of(
            [{"id": ENV, "name": "本地验收", "allow_dynamic_actions": False}]
        ),
        "/tasks": page_of(tasks),
        "/test-runs/run_cart": run_data("cart", 5, True),
    }
    items = []
    for i in [3, 1, 2]:
        key = f"child{i}"
        attempt = run_data(key, [7, 5, 3][i - 1])
        data["/test-runs/run_" + key] = attempt
        items.append(
            {
                "position": i,
                "kind": "API_FLOW" if i == 1 else "WEB_CASE",
                "version_id": f"v{i}",
                "environment_id": ENV,
                "name": ["API 订单流", "Web 购物车", "Web 错误密码"][i - 1],
                "task_id": attempt["task_id"],
                "status": "SUCCEEDED",
                "attempts": [attempt],
            }
        )
    data["/plan-runs/planrun_mix"] = {
        "task_id": "planrun_mix",
        "project_id": PROJECT,
        "status": "SUCCEEDED",
        "source": {
            "kind": "PLAN",
            "id": "plan_mix",
            "name": "订单与购物车回归",
            "revision": 1,
        },
        "summary": {
            "items": 3,
            "item_statuses": {"SUCCEEDED": 3},
            "attempts": 3,
            "steps": 15,
            "evidence": 3,
        },
        "items": items,
    }
    return data


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kw):
        super().__init__(*args, directory=str(DIST), **kw)

    def log_message(self, *args):
        pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if path.startswith("/api/v1/"):
            key = path[7:]
            if key in self.server.data or key in [
                "/test-plans",
                "/test-suites",
                "/tasks",
            ]:
                result = self.server.data.get(key, page_of([]))
                code = 200
            else:
                code = 404
                result = {
                    "error": {
                        "code": "FIXTURE_NOT_FOUND",
                        "message": "此接口不在视觉样本中",
                    }
                }
            payload = (
                result if isinstance(result, bytes) else json.dumps(result).encode()
            )
            self.send_response(code)
            if isinstance(result, bytes):
                if payload.startswith(b"PK"):
                    self.send_header("Content-Type", "application/zip")
                    self.send_header(
                        "Content-Disposition", 'attachment; filename="trace.zip"'
                    )
                else:
                    self.send_header("Content-Type", "image/png")
            else:
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        else:
            if not path.startswith("/assets/"):
                self.path = "/index.html"
            super().do_GET()


def save(name, data):
    (OUT / (name + ".json")).write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )


@pytest.fixture(scope="module")
def host():
    assert (DIST / "index.html").is_file()
    OUT.mkdir(parents=True, exist_ok=True)
    with (
        ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server,
        sync_playwright() as pw,
    ):
        server.data = frozen()
        save("fixture", server.data)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield pw, f"http://127.0.0.1:{server.server_port}", server
        finally:
            server.shutdown()


def launch(pw):
    return pw.chromium.launch(
        channel=os.getenv("P709_CHANNEL"),
        headless=True,
        downloads_path=str(OUT.resolve() / "downloads"),
    )


def tab(browser, url, restore=False):
    ctx = browser.new_context(
        base_url=url,
        viewport={"width": 1440, "height": 900},
        device_scale_factor=1,
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        reduced_motion="reduce",
        accept_downloads=True,
        color_scheme="light",
    )
    if not restore:
        ctx.add_init_script("""try {localStorage.setItem('jtp.project','proj_demo');
        localStorage.setItem('jtp.environment','env_local')} catch {}""")
    p = ctx.new_page()
    p.set_default_timeout(5000)
    return p


@pytest.fixture
def page(host, request):
    pw, url, server = host
    server.data = frozen()
    browser = launch(pw)
    p = tab(browser, url, request.node.name == "test_restore")
    p.context.tracing.start(screenshots=True, snapshots=True)
    try:
        yield p
    finally:
        shot(p, request.node.name)
        p.context.tracing.stop(path=OUT / (request.node.name + ".zip"))
        browser.close()


def shot(p, name):
    p.screenshot(path=OUT / (name + ".png"), animations="disabled")


def ready(p, path="/"):
    p.goto(path)
    p.locator(".main__inner h1").first.wait_for()
    p.evaluate("document.fonts.ready")


def size(p, w, h):
    p.set_viewport_size({"width": w, "height": h})


def theme(p):
    p.locator('button[aria-label$="主题"]').click()


def test_performance(host):
    pw, url, server = host
    server.data = frozen()
    entry = re.search(
        r'src="/(assets/index-[^"]+\.js)"',
        (DIST / "index.html").read_text(encoding="utf-8"),
    )[1]
    js = (DIST / entry).read_bytes()
    times = []
    for _ in range(5):
        browser = launch(pw)
        p = tab(browser, url)
        p.goto("/", wait_until="commit")
        # Same completion condition on both builds: scope, project metrics and most recent task painted.
        times.append(
            p.evaluate("""async () => {
            const deadline=performance.now()+6000;
            while (!document.querySelector('.main a[href*="task_cart"]') ||
                   !document.querySelector('.ctxpicker')?.innerText.includes('合成订单'))
            { if(performance.now()>deadline) throw Error('readiness timeout'); await new Promise(requestAnimationFrame) }
            await new Promise(requestAnimationFrame);
            return performance.now()
        }""")
        )
        version = browser.version
        browser.close()
    result = {
        "browser": version,
        "ms": times,
        "median": statistics.median(times),
        "entry": entry,
        "gzip": len(gzip.compress(js, compresslevel=9, mtime=0)),
        "sha256": hashlib.sha256(js).hexdigest(),
    }
    save("performance", result)
    print(result)
    if not BEFORE and os.getenv("P709_BASELINE"):
        baseline = BASE / os.environ["P709_BASELINE"]
        ref = json.loads((baseline / "performance.json").read_text())
        assert ref["browser"] == version
        assert (baseline / "fixture.json").read_bytes() == (
            OUT / "fixture.json"
        ).read_bytes()
        assert result["gzip"] <= ref["gzip"] * 1.10
        assert result["median"] <= ref["median"] * 1.20


def unobstructed(p, selector):
    return p.locator(selector).evaluate_all("""els => els.length>0 && els.every(el=>{
        const b=el.getBoundingClientRect()
        return b.width>0 && b.height>0 && b.left>=0 && b.top>=0 && b.right<=innerWidth && b.bottom<=innerHeight
          && el.contains(document.elementFromPoint(b.left+b.width/2,b.top+b.height/2))
    })""")


def test_workbench(page, host):
    p = page
    ready(p)
    p.locator('.main a[href*="task_cart"]').first.wait_for()
    for w, h in SIZES:
        size(p, w, h)
        p.locator(".ctxpicker__btn").first.wait_for()
        p.wait_for_function("() => document.querySelector('.main').scrollTop===0")
        shot(p, "home-" + str(w))
        if not BEFORE:
            assert unobstructed(
                p, ".ctxpicker__btn, .searchtrigger, .topbar button[aria-label$=主题]"
            )
            assert unobstructed(
                p, ".overview-mobile" if w == 390 else ".overview-head a"
            )
            if w == 1440:
                assert p.locator(".nav").bounding_box()["width"] == 232
    save(
        "layout",
        p.evaluate("""() => ({dpr:devicePixelRatio, zoom:visualViewport.scale,
       font:getComputedStyle(document.body).fontFamily,
       firstTask:document.querySelector('.main a[href*="task_cart"]').getBoundingClientRect().top,
       context:[...document.querySelectorAll('.ctxpicker__btn')].map(x=>x.getBoundingClientRect())})"""),
    )
    if not BEFORE:
        assert p.locator(".overview-stats strong").all_text_contents() == [
            "12",
            "2",
            "1",
            "9",
        ]
        assert p.locator(".overview-mobile").bounding_box()["y"] < 800
        assert "run_cart" in p.locator(".last-failure a").first.get_attribute("href")
    host[2].data["/projects"]["items"][0]["name"] = "超长项目名称" + "LongTitle" * 25
    p.reload()
    p.get_by_text(re.compile("超长项目名称")).first.wait_for()
    shot(p, "long")
    if not BEFORE:
        assert unobstructed(p, ".overview-mobile, .ctxpicker__btn")
        assert max(overflow(p).values()) <= 1
        assert p.locator(".ctxpicker__kind").first.bounding_box()["height"] < 24
    host[2].data["/tasks"] = page_of([])
    p.reload()
    p.get_by_text("暂无任务", exact=True).first.wait_for()
    shot(p, "empty")


def test_evidence(page):
    p = page
    ready(p, RUN)
    p.get_by_text("核对购物车数量", exact=True).first.wait_for()
    theme(p)
    shot(p, "run")
    if not BEFORE:
        assert unobstructed(p, ".step-focus .btn")
        p.get_by_role("button", name="展开运行明细").click()
        expect(p.get_by_text("步骤级断言", exact=True)).to_be_visible()
        expect(p.get_by_text("证据摘要", exact=True).first).to_be_visible()
        shot(p, "expanded")
        p.get_by_role("button", name="收起运行明细").click()
        expect(p.locator("#run-breakdown")).to_be_hidden()
        p.locator(".step-index button").first.click()
        expect(p.locator(".step-focus h2")).to_contain_text("注册合成账号")
        p.locator(".step-index button").last.click()
        expect(p.locator(".step-focus")).to_contain_text("0 / 1")
        theme(p)
        expect(p.locator(".step-index [aria-pressed=true]")).to_contain_text(
            "核对购物车数量"
        )
        p.get_by_role("button", name="查看失败截图").click()
        expect(p).to_have_url(re.compile("attachment=screen"))
        expect(p.get_by_role("dialog")).to_be_visible()
        expect(p.get_by_text("截图暂时无法加载")).to_be_visible()


def test_report(page):
    p = page
    ready(p, PLAN)
    p.get_by_text("Web 错误密码", exact=True).first.wait_for()
    size(p, 1268, 900)
    target = (
        p.get_by_text("计划执行结果", exact=True).first.locator(
            "xpath=ancestor::*[contains(concat(' ',normalize-space(@class),' '),' card ')][1]"
        )
        if BEFORE
        else p.locator(".plan-report")
    )
    target.evaluate("x=>x.scrollIntoView({block:'start'})")
    box = target.bounding_box()
    p.screenshot(
        path=OUT / "plan.png",
        clip={"x": round(box["x"]), "y": round(box["y"]), "width": 980, "height": 571},
    )
    if not BEFORE:
        expect(target.locator("tbody tr td:first-child")).to_have_text(
            ["01", "02", "03"]
        )
        expect(target.locator("strong")).to_have_text(["3 项", "3 次", "15 步", "3 件"])
        assert [x.get_attribute("href") for x in target.locator("tbody a").all()] == [
            f"/exec/runs/run_child{i}?project=proj_demo" for i in (1, 2, 3)
        ]
        target.locator("tbody a").nth(1).click()
        expect(p.get_by_text("运行 run_child2", exact=True)).to_be_visible()


def overflow(p):
    return p.evaluate("""() => Object.fromEntries(['html','.shell','.main','.topbar','.nav'].map(s=>{
      const x=document.querySelector(s); return [s,x ? x.scrollWidth-x.clientWidth : 0]
    }))""")


def test_matrix(host):
    pw, url, server = host
    browser = launch(pw)
    p = tab(browser, url)
    routes = re.findall(
        r"route:\s*'([^']+)'",
        Path("frontend/src/app/modules.ts").read_text(encoding="utf-8"),
    )
    assert len(routes) == len(set(routes)) >= 36
    errors = []
    p.on("pageerror", lambda e: errors.append(str(e)))
    rows = []
    server.data = frozen()
    try:
        for index, route in enumerate(routes):
            p.context.tracing.start(screenshots=True, snapshots=True)
            errors.clear()
            start = len(rows)
            try:
                p.goto(route.replace(":runId", "run_cart"))
                p.wait_for_function("""() => {
                    const root=document.querySelector('.main__inner')
                    return root?.innerText.trim() && !root.querySelector(':scope > p[role=status]')
                }""")
                p.evaluate("document.fonts.ready")
                for w, h in SIZES:
                    size(p, w, h)
                    p.wait_for_function(
                        "() => !!document.querySelector('.nav') === (innerWidth>860)"
                    )
                    for _ in range(2):
                        p.evaluate(
                            "() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true))))"
                        )
                        mode = p.locator("html").get_attribute("data-theme")
                        delta = overflow(p)
                        fail = bool(
                            errors
                            or max(delta.values()) > 1
                            or p.locator(".main h1").filter(has_text="加载失败").count()
                        )
                        rows.append(
                            {
                                "route": route,
                                "width": w,
                                "theme": mode,
                                "overflow": delta,
                                "errors": errors.copy(),
                                "fail": fail,
                                "feedback": p.locator(".main [role=alert]").count(),
                            }
                        )
                        if fail or w in (1440, 390) and mode == "light":
                            shot(p, f"route-{index}-{w}-{mode}")
                        theme(p)
            except Error as err:
                rows.append({"route": route, "fail": True, "error": str(err)[:180]})
                shot(p, f"route-{index}-error")
            failed = any(r["fail"] for r in rows[start:])
            p.context.tracing.stop(path=OUT / f"route-{index}.zip" if failed else None)
            save("matrix", rows)
    finally:
        browser.close()
    failures = [x for x in rows if x["fail"]]
    print("matrix", len(rows), "issues", len(failures))
    if not BEFORE:
        assert not failures and len(rows) == 8 * len(routes)


def test_states(page):
    p = page
    ready(p)
    trigger = p.locator(".searchtrigger")
    trigger.focus()
    p.keyboard.press("Control+k")
    p.locator(".palette__input").wait_for()
    p.keyboard.press("Shift+Tab")
    assert p.evaluate("!!document.activeElement.closest('[role=dialog]')")
    p.keyboard.press("Tab")
    assert p.evaluate("!!document.activeElement.closest('[role=dialog]')")
    shot(p, "keyboard")
    p.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    expect(trigger).to_have_css("outline-width", "2px")
    expect(trigger).to_have_css("outline-style", "solid")
    shot(p, "focus")
    p.locator(".ctxpicker__btn").first.click()
    shot(p, "projects")
    p.keyboard.press("Escape")
    bar = p.locator(".bars__fill").first
    bar.wait_for(state="attached")
    p.locator(".bars").first.scroll_into_view_if_needed()
    shot(p, "chart")
    save("chart", bar.bounding_box())
    if not BEFORE:
        assert bar.is_visible() and bar.bounding_box()["width"] > 0
    bg = "x=>getComputedStyle(x).backgroundColor"
    light = bar.evaluate(bg)
    theme(p)
    dark = bar.evaluate(bg)
    assert light != dark
    p.reload()
    expect(p.locator("html")).to_have_attribute("data-theme", "dark")
    ready(p, "/api/collections")
    field = p.locator("textarea").first
    field.fill('{"name":"p709"}')
    editor = field.evaluate(bg)
    shot(p, "editor")
    theme(p)
    expect(field).to_have_value('{"name":"p709"}')
    assert editor != field.evaluate(bg)
    save("theme", {"chart": [light, dark], "editor": [field.evaluate(bg), editor]})
    size(p, 390, 844)
    pending = []
    p.route("**/api/v1/tasks?*", lambda route: pending.append(route))
    ready(p)
    p.locator(".main .skeleton").first.wait_for()
    shot(p, "loading")
    for route in pending:
        route.fulfill(
            status=400, json={"error": {"code": "VISUAL", "message": "X" * 210}}
        )
    p.unroute("**/api/v1/tasks?*")
    p.route(
        "**/api/v1/tasks?*",
        lambda route: route.fulfill(
            status=400, json={"error": {"code": "VISUAL", "message": "X" * 210}}
        ),
    )
    p.locator(".main .state--error").first.wait_for()
    p.locator(".main .state--error").first.scroll_into_view_if_needed()
    shot(p, "error")
    save("error", overflow(p))
    if not BEFORE:
        assert max(overflow(p).values()) <= 1
    p.unroute("**/api/v1/tasks?*")
    p.locator(".main .state--error button").first.click()
    p.locator('.main a[href*="task_cart"]').first.wait_for()
    p.add_init_script("Storage.prototype.setItem=()=>{throw new Error('unavailable')}")
    p.reload()
    p.locator(".sessionbar").wait_for()
    shot(p, "storage")
    theme(p)
    expect(p.locator("html")).to_have_attribute("data-theme", "dark")


def test_role(page):
    p = page
    ready(p, "/web/snapshots")
    p.get_by_role("button", name="采集快照").first.click()
    p.get_by_role("button", name="添加候选", exact=True).click()
    p.get_by_placeholder("login_button").fill("cart_check")
    p.get_by_label("策略").first.select_option("role")
    p.get_by_placeholder("button", exact=True).fill("button")
    submit = p.get_by_role("button", name="开始采集")
    expect(submit).to_be_disabled()
    shot(p, "role")
    p.get_by_placeholder("登录", exact=True).fill("加入购物车")
    expect(submit).to_be_enabled()


@pytest.mark.skipif(
    not os.getenv("P709_RESTORE"), reason="Local P7-05 restore not selected"
)
def test_restore(page, host):
    """Keep credentials outside the browser and its trace. Only forward local GETs."""
    import requests

    p = page
    project = "proj_b62fc5f8d30c4f14b8ee4961"
    run = "run_22ad61b1ebc14ae08ca1fa86"
    home = Path(os.environ["LOCALAPPDATA"]) / "jtp-p705" / "drtql3qf"
    session = requests.Session()
    session.trust_env = False
    session.headers.update(
        {"Authorization": "Bearer " + (home / "restore.token").read_text().strip()}
    )
    calls = []

    def read(key, query=""):
        response = session.get(
            "http://127.0.0.1:18085/api/v1" + key + query,
            allow_redirects=False,
            timeout=8,
        )
        calls.append(
            {
                "path": key,
                "status": response.status_code,
                "size": len(response.content),
                "sha256": hashlib.sha256(response.content).hexdigest(),
            }
        )
        response.raise_for_status()
        host[2].data[key] = (
            response.content if "/attachments/" in key else response.json()
        )

    query = "?project_id=" + project
    read("/projects", "?page_size=200")
    read("/projects/" + project + "/environments")
    read("/tasks", query)
    path = "/test-runs/" + run
    read(path, query)
    for attachment in host[2].data[path]["attachments"]:
        read(path + "/attachments/" + attachment["id"], query)
    save("restore", calls)
    p.add_init_script(
        "localStorage.setItem('jtp.project','"
        + project
        + "');localStorage.setItem('jtp.environment','env_bdfac06a35444433a5d84823')"
    )
    ready(p)
    expect(p.locator(".overview-stats strong").first).to_have_text("2")
    link = p.locator(".last-failure a")
    expect(link).to_have_attribute("href", f"/exec/runs/{run}?project={project}")
    shot(p, "restore-home")
    link.click()
    expect(p.locator(".run-summary")).to_contain_text("UI_ASSERTION_FAILED")
    expect(p.locator(".step-index button")).to_have_count(5)
    theme(p)
    shot(p, "restore-run")
    with p.expect_download() as download:
        p.get_by_role("link", name="下载受控 Trace", exact=True).click()
    archive = download.value.path().read_bytes()
    assert archive.startswith(b"PK")
    p.get_by_role("button", name="查看失败截图").click()
    p.wait_for_function(
        "() => document.querySelector('[role=dialog] img')?.naturalWidth > 0"
    )
    shot(p, "restore-preview")
    expected = Path("artifacts/p705/drtql3qf/download")
    files = [
        hashlib.sha256((expected / f).read_bytes()).hexdigest()
        for f in ("failure.png", "trace.zip")
    ]
    assert hashlib.sha256(archive).hexdigest() == files[1]
    assert set(files) == {r["sha256"] for r in calls if "/attachments/" in r["path"]}
    save("restore", calls)
    assert all(r["status"] == 200 for r in calls)
