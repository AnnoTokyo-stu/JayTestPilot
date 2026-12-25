"""阶段 0 测试夹具：浏览器会话、运行证据目录、失败取证。

证据规则（对应实施计划 POC-03 / POC-07 的验收点）：
- 每次 pytest 会话生成一个 run_id，所有产物落在 artifacts/runs/<run_id>/；
- 无论成功失败都写 metadata.json 与 summary.json；
- 失败用例额外保存整页截图与 Playwright Trace，便于复盘。
"""

from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import re
import secrets
import time
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, Route, sync_playwright

from browsers import ui

REPO_ROOT = Path(__file__).resolve().parents[2]
ARTIFACTS_ROOT = Path(os.environ.get("ARTIFACTS_DIR", REPO_ROOT / "artifacts")).resolve()


def _new_run_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    return f"run_{stamp}_{uuid.uuid4().hex[:6]}"


@pytest.fixture(scope="session")
def run_id() -> str:
    return os.environ.get("JAYTESTPILOT_RUN_ID") or _new_run_id()


@pytest.fixture(scope="session")
def run_dir(run_id: str) -> Iterator[Path]:
    path = ARTIFACTS_ROOT / "runs" / run_id
    (path / "screenshot").mkdir(parents=True, exist_ok=True)
    (path / "trace").mkdir(parents=True, exist_ok=True)

    metadata = {
        "run_id": run_id,
        "started_at": datetime.now(UTC).isoformat(),
        "sut_base_url": os.environ.get("SUT_UI_BASE_URL", "http://127.0.0.1:3000"),
        "browser_engine": os.environ.get("BROWSER_ENGINE", "chromium"),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "playwright": importlib.metadata.version("playwright"),
        "tool": "JayTestPilot phase0",
    }
    (path / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    yield path

    cases_path = path / "cases.jsonl"
    cases: list[dict[str, object]] = []
    if cases_path.exists():
        cases = [json.loads(line) for line in cases_path.read_text("utf-8").splitlines() if line]

    metadata["finished_at"] = datetime.now(UTC).isoformat()
    (path / "metadata.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = {
        "run_id": run_id,
        "total": len(cases),
        "passed": sum(1 for c in cases if c["status"] == "passed"),
        "failed": sum(1 for c in cases if c["status"] == "failed"),
        "cases": cases,
    }
    (path / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )


@pytest.fixture(scope="session")
def playwright_instance() -> Iterator[Playwright]:
    with sync_playwright() as playwright:
        yield playwright


@pytest.fixture(scope="session")
def browser(playwright_instance: Playwright, run_dir: Path) -> Iterator[Browser]:
    engine = os.environ.get("BROWSER_ENGINE", "chromium")
    browser_type = getattr(playwright_instance, engine)
    browser = browser_type.launch(headless=os.environ.get("BROWSER_HEADLESS", "true") == "true")
    yield browser
    browser.close()


@pytest.fixture
def context(browser: Browser) -> Iterator[BrowserContext]:
    base_url = ui.base_url()
    allowed = urlsplit(base_url)
    ctx = browser.new_context(
        viewport={"width": 1280, "height": 900},
        base_url=base_url,
        service_workers="block",
    )

    def route_to_sut(route: Route) -> None:
        target = urlsplit(route.request.url)
        if (target.scheme, target.netloc) == (allowed.scheme, allowed.netloc):
            route.continue_()
        else:
            route.abort()

    ctx.route(re.compile(r"^https?://"), route_to_sut)
    ctx.set_default_timeout(int(os.environ.get("DEFAULT_TIMEOUT_MS", "15000")))
    ctx.tracing.start(screenshots=True, snapshots=True, sources=True)
    yield ctx
    ctx.close()


@pytest.fixture
def page(context: BrowserContext, request: pytest.FixtureRequest, run_dir: Path) -> Iterator[Page]:
    page = context.new_page()
    started = time.time()
    yield page

    report = getattr(request.node, "rep_call", None) or getattr(request.node, "rep_setup", None)
    status = report.outcome if report else "error"
    artifacts: dict[str, str] = {}

    if status == "failed":
        screenshot_path = run_dir / "screenshot" / f"{request.node.name}.png"
        trace_path = run_dir / "trace" / f"{request.node.name}.zip"
        page.screenshot(path=str(screenshot_path), full_page=True)
        context.tracing.stop(path=str(trace_path))
        artifacts = {
            "screenshot": str(screenshot_path.relative_to(run_dir)),
            "trace": str(trace_path.relative_to(run_dir)),
        }
    else:
        context.tracing.stop()

    page.close()

    with (run_dir / "cases.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "case": request.node.name,
                    "status": status,
                    "duration_s": round(time.time() - started, 2),
                    "artifacts": artifacts,
                    "recorded_at": datetime.now(UTC).isoformat(),
                },
                ensure_ascii=False,
            )
            + "\n"
        )


@pytest.fixture
def credentials(page: Page) -> ui.Credentials:
    email = os.environ.get("SUT_TEST_EMAIL")
    password = os.environ.get("SUT_TEST_PASSWORD")
    if email or password:
        if not email or not password:
            pytest.fail("Set both SUT_TEST_EMAIL and SUT_TEST_PASSWORD")
        return ui.Credentials(email, password)

    account = ui.Credentials(
        email=f"phase0-{uuid.uuid4().hex}@example.test",
        password=secrets.token_urlsafe(18),
    )
    response = page.request.post(
        "/api/Users",
        data={
            "email": account.email,
            "password": account.password,
            "passwordRepeat": account.password,
        },
    )
    assert response.status == 201, f"Synthetic account registration returned {response.status}"
    return account


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo) -> Iterator[None]:
    outcome = yield
    report = outcome.get_result()
    setattr(item, f"rep_{report.when}", report)
