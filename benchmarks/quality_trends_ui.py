"""Check populated quality charts in Chromium against the seeded project."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

expect.set_options(timeout=15000)
parser = argparse.ArgumentParser()
parser.add_argument("evidence", type=Path)
parser.add_argument("--chromium", type=Path)
parser.add_argument("--with-model-usage", action="store_true")
args = parser.parse_args()
out = args.evidence
seed = json.loads((out / "seed.json").read_text(encoding="utf-8"))
host = "http://127.0.0.1:5173"

GEOMETRY = """() => {
    const nodes = (selector) => [...document.querySelectorAll(selector)];
    const box = (el) => el.getBoundingClientRect();
    const intersects = (a, b) => a.left < b.right - 1 && b.left < a.right - 1 &&
      a.top < b.bottom - 1 && b.top < a.bottom - 1;
    const textBox = (el) => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return range.getBoundingClientRect();
    };
    const badPairs = (items) => items.flatMap((a, i) =>
      items.slice(i + 1).filter((b) => intersects(a, b))).length;
    const sections = nodes(".quality-section").map(box);
    const figures = nodes("[data-quality-chart]");
    const content = box(document.querySelector(".quality-sections"));
    const strayFigures = figures.filter((el) => {
      const r = box(el);
      return r.left < content.left - 1 || r.right > content.right + 1 || el.scrollWidth > el.clientWidth + 1;
    }).length;
    const bars = nodes(".quality-bars");
    const badColumns = bars.reduce((n, plot) => n + badPairs([...plot.children].map(box)), 0);
    const labels = bars.flatMap((plot) => [...plot.querySelectorAll(".quality-bar-label,.quality-bar-value")]);
    const strayLabels = labels.filter((label) => {
      const r = textBox(label), parent = box(label.closest("li"));
      return r.left < parent.left - 1 || r.right > parent.right + 1;
    }).length;
    const stackedMarks = nodes(".quality-bar-slot,.quality-reason-track")
      .filter((slot) => slot.children.length > 1).length;
    const inputOverlap = badPairs(nodes(".quality-filters input,.quality-filters select,.quality-apply").map(box));
    return {
        sections: sections.length, figures: figures.length, sectionOverlap: badPairs(sections),
        chartOverlap: badPairs(figures.map(box)), strayFigures, badColumns, strayLabels,
        stackedMarks, inputOverlap,
        pageOverflow: document.documentElement.scrollWidth > window.innerWidth,
    };
}"""

def open_report(browser, width, project=None):
    context = browser.new_context(viewport={"width": width, "height": 960}, locale="zh-CN")
    context.add_init_script(
        "localStorage.setItem('jtp.project', " + json.dumps(project or seed["project"]) + ")"
    )
    page = context.new_page()
    page.goto(host + "/exec/trends")
    expect(page.get_by_role("heading", name="质量趋势", exact=True)).to_be_visible()
    page.get_by_label("开始日期").fill(seed["date_start"])
    page.get_by_label("结束日期").fill(seed["date_end"])
    page.get_by_label("汇总频率").select_option("day")
    page.get_by_role("button", name="应用筛选").click()
    return context, page

def section(page, title):
    return page.get_by_role("region", name=title, exact=True)

def snapshot(page, title, filename):
    section(page, title).locator("[data-quality-chart]").first.screenshot(path=out / filename)

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=args.chromium, args=["--disable-gpu"])
    desktop, page = open_report(browser, 1440)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    execution = section(page, "执行趋势")
    expect(execution.get_by_text("63.6%", exact=True)).to_be_visible()
    expect(execution.get_by_role("figure", name="通过率趋势")).to_be_visible()
    assert execution.locator(".quality-bars > li").count() == 6
    select = page.get_by_label("执行图表指标")
    select.select_option("inconsistent_groups")
    expect(execution.get_by_role("figure", name="结果不一致组数趋势")).to_be_visible()
    select.select_option("pass_rate")
    page.screenshot(path=out / "desktop-overview.png", animations="disabled")
    snapshot(page, "执行趋势", "desktop-execution-chart.png")

    failures = section(page, "失败分布与稳定性")
    failures.get_by_role("button", name="页面断言失败 1 次").click()
    expect(failures.get_by_text("失败步骤 cart", exact=True)).to_be_visible()
    assert failures.get_by_role("link", name="打开运行与证据").get_attribute("href") == "/exec/runs/" + seed["failed_run"]
    snapshot(page, "失败分布与稳定性", "desktop-failure-chart.png")

    coverage = section(page, "需求与自动化覆盖")
    coverage.get_by_role("combobox", name="覆盖快照").select_option(seed["coverage"]["before"])
    expect(coverage.get_by_text("待评审", exact=True).first).to_be_visible()
    requirement_link = coverage.get_by_role("link", name="打开需求").first.get_attribute("href")
    assert requirement_link == "/design/requirements?requirement=" + seed["requirement"]
    coverage.get_by_role("combobox", name="覆盖快照").select_option(seed["coverage"]["approved"])
    expect(coverage.get_by_text("有批准用例 · 有批准脚本", exact=True)).to_be_visible()
    coverage.get_by_role("combobox", name="覆盖快照").select_option(seed["coverage"]["after"])
    expect(coverage.get_by_text("有批准用例 · 有批准脚本 · 最近通过", exact=True)).to_be_visible()
    snapshot(page, "需求与自动化覆盖", "desktop-coverage-chart.png")

    coverage.get_by_role("button", name="保存覆盖快照").click()
    expect(coverage.get_by_text("覆盖快照已保存", exact=False)).to_be_visible()

    agent = section(page, "Agent 质量变化")
    chart = agent.get_by_role("figure", name="Agent 退步项数")
    chart.get_by_role("button", name="第 2 轮 · cart-failure-v1，3", exact=True).click()
    expect(agent.get_by_text("退步 3 项", exact=False)).to_be_visible()
    evaluation_link = agent.get_by_role("link", name="查看评测明细").get_attribute("href")
    assert "baseline=" in evaluation_link
    snapshot(page, "Agent 质量变化", "desktop-agent-regression.png")
    chart.get_by_role("button", name="第 3 轮 · cart-failure-v2，0", exact=True).click()
    expect(agent.get_by_text("退步 0 项", exact=False)).to_be_visible()
    if args.with_model_usage:
        calls = section(page, "模型用量与费用")
        expect(calls.get_by_text("6 次实际费用未采集", exact=False).first).to_be_visible()
        cost_page = desktop.new_page()
        cost_page.goto(host + calls.get_by_role("link", name="查看调用明细").get_attribute("href"))
        expect(cost_page.get_by_role("heading", name="模型调用与费用", exact=True)).to_be_visible()
        target = cost_page.get_by_role("link", name="查看评测 · diagnosis.1").first
        expect(target).to_be_visible()
        target.click()
        expect(cost_page.get_by_text("6 次实际费用未采集", exact=False).first).to_be_visible()
        cost_page.close()
    assert not errors, errors
    linked = desktop.new_page()
    linked.goto(host + requirement_link)
    expect(linked.get_by_text("需求详情", exact=True)).to_be_visible()
    linked.goto(host + evaluation_link)
    expect(linked.get_by_text("可比 18 项，退步 3 项", exact=False)).to_be_visible()
    linked.close()

    audit = {}
    widths = [320, 360, 390, 600, 768, 1024, 1440]
    chart_count = 5 if args.with_model_usage else 4
    for width in widths:
        context, view = open_report(browser, width)
        expect(section(view, "执行趋势").get_by_text("63.6%", exact=True)).to_be_visible()
        expect(view.get_by_role("figure", name="Agent 退步项数")).to_be_visible()
        if args.with_model_usage:
            expect(view.get_by_role("figure", name="模型调用次数")).to_be_visible()
        geometry = view.evaluate(GEOMETRY)
        audit[width] = geometry
        print("viewport", width, geometry, flush=True)
        assert geometry["sections"] == chart_count and geometry["figures"] == chart_count, (width, geometry)
        assert not any(value for key, value in geometry.items() if key not in {"sections", "figures"}), (width, geometry)
        if width == 390:
            snapshot(view, "执行趋势", "mobile-execution-chart.png")
            snapshot(view, "失败分布与稳定性", "mobile-failure-chart.png")
            snapshot(view, "需求与自动化覆盖", "mobile-coverage-chart.png")
            snapshot(view, "Agent 质量变化", "mobile-agent-chart.png")
            view.get_by_role("button", name="切换到深色主题").click()
            expect(view.locator("html")).to_have_attribute("data-theme", "dark")
            assert view.evaluate(GEOMETRY) == geometry
            snapshot(view, "执行趋势", "mobile-dark-execution.png")
        if width == 320:
            snapshot(view, "执行趋势", "narrow-320-execution.png")
            if args.with_model_usage:
                snapshot(view, "模型用量与费用", "narrow-320-model-usage.png")
            for field, value, figure in (
                ("执行图表指标", "total", "执行总数趋势"),
                ("执行图表指标", "inconsistent_groups", "结果不一致组数趋势"),
                ("覆盖图表指标", "script_ready", "有批准脚本覆盖趋势"),
                ("覆盖图表指标", "execution_passed", "最近执行通过覆盖趋势"),
                ("Agent 图表指标", "pass_rate", "Agent 可比题通过率"),
            ):
                view.get_by_label(field).select_option(value)
                expect(view.get_by_role("figure", name=figure)).to_be_visible()
                details = view.evaluate(GEOMETRY)
                assert not any(v for k, v in details.items() if k not in {"sections", "figures"}), details
        context.close()

    failures.get_by_role("link", name="打开运行与证据").click()
    page.wait_for_url("**/exec/runs/" + seed["failed_run"])
    expect(page.get_by_text("UI_ASSERTION_FAILED", exact=True).first).to_be_visible()
    desktop.close()
    empty, clean = open_report(browser, 390, seed["empty_project"])
    expect(clean.get_by_text("这个范围内没有执行记录", exact=True)).to_be_visible()
    expect(clean.get_by_text("选定日期内没有已导入的 Agent 评测。", exact=True)).to_be_visible()
    assert clean.locator("[data-quality-chart]").count() == 0
    clean.screenshot(path=out / "mobile-empty.png", animations="disabled")
    empty.close()
    (out / "browser-verified.json").write_text(json.dumps({
        "screen_widths": widths, "geometry": audit, "project": seed["project"], "charts": chart_count,
        "passed_run": seed["passed_run"], "failed_run": seed["failed_run"], "js_errors": errors,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Quality Trends browser checks passed for widths", widths, flush=True)
