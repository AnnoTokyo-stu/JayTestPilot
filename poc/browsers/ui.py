"""Juice Shop 20.5.0 的页面操作封装。

约束（见 AGENTS.md）：
- 只用语义化定位（role / label / aria-label / 稳定 id），不写 XPath，不用 nth 盲选；
- 不使用固定 sleep 作为等待手段，全部依赖 Playwright 的自动等待与 expect 重试；
- 每个函数只做一件事，便于后续把同一套定位策略复用到 Locator 资产与 Test IR。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from playwright.sync_api import Locator, Page, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

DEFAULT_BASE_URL = "http://127.0.0.1:3000"
DOCKER_BASE_URL = "http://juice-shop:3000"


@dataclass(frozen=True)
class Credentials:
    email: str
    password: str = field(repr=False)


def base_url() -> str:
    url = os.environ.get("SUT_UI_BASE_URL", DEFAULT_BASE_URL)
    if url == DOCKER_BASE_URL and os.environ.get("JAYTESTPILOT_DOCKER_RUNNER") == "1":
        return url
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "::1", "localhost"}:
        raise ValueError("POC requires a local loopback Juice Shop URL")
    return url


def _clear_backdrop(page: Page) -> None:
    """清掉可能残留的遮罩层。

    Angular Material 的菜单与对话框会留下 .cdk-overlay-backdrop，
    它虽然不可见但会拦截点击，是这类 SPA 最常见的假失败来源。
    """
    backdrop = page.locator(".cdk-overlay-backdrop")
    if backdrop.count() > 0:
        page.keyboard.press("Escape")
        expect(backdrop).to_have_count(0)


def _close_if_appears(page: Page, selector: str, *, timeout_ms: int = 1500) -> bool:
    """等待某个浮层出现（最多 timeout_ms）并关闭它。

    实测：Juice Shop 的欢迎对话框是**异步渲染**的，页面 load 之后才弹出。
    如果只在 goto 之后立即判断可见性，会漏掉它，随后它会盖住登录表单造成假失败。
    """
    locator = page.locator(selector).first
    try:
        locator.wait_for(state="visible", timeout=timeout_ms)
    except PlaywrightTimeoutError:
        return False
    # Angular Material 的遮罩层会拦截指针命中检测，普通 click() 时好时坏。
    # 元素本身仍由 aria-label 精确定位，这里只是换一种确定性的点击派发方式。
    locator.dispatch_event("click")
    expect(locator).to_be_hidden()
    return True


def dismiss_overlays(page: Page) -> None:
    """关闭欢迎横幅、Cookie 提示与挑战提示。

    按 aria-label 精确定位，不依赖按钮文案（文案会随界面语言变化）。
    这些元素关闭后仍留在 DOM 里，所以必须判断可见性，不能只数个数。
    """
    _close_if_appears(page, '[aria-label="Close Welcome Banner"]', timeout_ms=5000)
    _close_if_appears(page, '[aria-label="dismiss cookie message"]', timeout_ms=1500)
    _close_if_appears(page, 'button[aria-label="X"]', timeout_ms=500)
    _clear_backdrop(page)


def open_home(page: Page) -> None:
    page.goto(base_url(), wait_until="domcontentloaded")
    expect(page).to_have_title("OWASP Juice Shop")
    dismiss_overlays(page)


def open_account_menu(page: Page) -> None:
    _clear_backdrop(page)
    # 同上：账号菜单按钮被遮罩层覆盖时 click() 会卡在可操作性检查上，
    # 实测该按钮位置稳定、语义明确，用 dispatch_event 派发点击可确定性展开菜单。
    page.locator("#navbarAccount").dispatch_event("click")
    # 页面里存在多个 mat-menu 容器（隐藏的不止一个），必须用可见的菜单项判断展开状态
    expect(page.get_by_role("menuitem").first).to_be_visible()


def close_account_menu(page: Page) -> None:
    page.get_by_role("menuitem").first.press("Escape")
    expect(page.locator(".cdk-overlay-backdrop")).to_have_count(0)


def open_login(page: Page) -> None:
    """通过账号菜单进入登录页。"""
    open_account_menu(page)
    page.get_by_role("menuitem").filter(has_text="Login").first.dispatch_event("click")
    expect(page.locator("#login-form")).to_be_visible()


def login(page: Page, credentials: Credentials) -> None:
    open_login(page)
    page.locator("#email").fill(credentials.email)
    page.locator("#password").fill(credentials.password)
    page.locator("#loginButton").dispatch_event("click")
    expect_logged_in(page, credentials.email)


def expect_logged_in(page: Page, email: str) -> None:
    """登录后跳转到搜索页，且账号菜单显示本次登录的邮箱。"""
    # 登录成功的第一个确定性信号：SPA 跳转到搜索结果页（未登录时不会跳）
    expect(page).to_have_url(re.compile(r"#/search"))
    open_account_menu(page)
    # 该菜单项的 aria-label 是 "Go to user profile"，覆盖了可见文本，
    # 所以不能用可访问名称匹配邮箱，必须按可见文本过滤。
    expect(page.get_by_role("menuitem").filter(has_text=email)).to_be_visible()
    close_account_menu(page)


def expect_logged_out(page: Page) -> None:
    open_account_menu(page)
    expect(page.get_by_role("menuitem").filter(has_text="Login")).to_be_visible()
    close_account_menu(page)


def open_search(page: Page) -> Locator:
    _clear_backdrop(page)
    page.locator('[aria-label="Open search"], [aria-label="Click to search"]').first.click()
    search_input = page.locator("mat-toolbar input[type='text']").first
    expect(search_input).to_be_visible()
    return search_input


def search_products(page: Page, query: str, search_input: Locator | None = None) -> None:
    """用顶部搜索框搜索，并等待结果页就绪。"""
    if search_input is None:
        search_input = open_search(page)
    search_input.click()
    search_input.fill(query)
    search_input.press("Enter")
    expect(page).to_have_url(re.compile(rf"q={re.escape(query)}"))
    # 结果由 Angular 异步渲染，必须等到商品卡片真正出现才算搜索完成。
    # （本基线固定使用有结果的搜索词；无结果场景在 API 测试里覆盖。）
    expect(page.locator("app-product.product").first).to_be_visible()
    unrelated = re.compile(rf"^(?!.*{re.escape(query)})", re.IGNORECASE)
    expect(page.locator("app-product.product .name").filter(has_text=unrelated)).to_have_count(0)


def product_names(page: Page) -> list[str]:
    return [name.strip() for name in page.locator("app-product.product .name").all_inner_texts()]


def cart_badge(page: Page) -> Locator:
    return page.locator('[aria-label="Show the shopping cart"]')


def cart_count(page: Page) -> int:
    """读取购物车角标里的商品数量。"""
    match = re.search(r"(\d+)", cart_badge(page).inner_text())
    return int(match.group(1)) if match else 0


def add_to_basket_by_name(page: Page, product_name: str) -> None:
    """在结果页把指定商品加入购物车。

    定位策略：以卡片内的可见名称为锚点，再定位同一张卡片内的加入按钮，
    并强制校验唯一性——不唯一就不能继续，避免误点其它商品。
    """
    card = page.locator("app-product.product").filter(has=page.get_by_text(product_name, exact=True))
    expect(card).to_have_count(1)

    expected_count = cart_count(page) + 1
    card.get_by_role("button", name="Add to Basket").click()
    # 业务信号：购物车角标数量 +1（比匹配提示文案稳妥，文案随版本变化）
    expect(cart_badge(page)).to_have_text(re.compile(rf"Basket\s*{expected_count}\b"))


def open_basket(page: Page) -> None:
    page.locator('[aria-label="Show the shopping cart"]').click()
    expect(page).to_have_url(re.compile(r"#/basket"))
    expect(page.locator("mat-table")).to_be_visible()
    # 表格外框先出现、数据行后渲染，必须等第一行真正渲染出来
    expect(page.locator("mat-row").first).to_be_visible()


def basket_rows(page: Page) -> list[dict[str, str]]:
    """返回购物车行。

    实测 Juice Shop 20.5.0 的购物车表格表头单元格只有图标、没有可读文本，
    因此无法按表头做列映射；实际列序固定为：
    [0] 商品图（空文本） [1] 商品名 [2] 数量 [3] 单价 [4] 删除按钮
    这里按稳定列序取值，并对商品名做非空校验，避免静默取错列。
    """
    rows: list[dict[str, str]] = []
    for row in page.locator("mat-row").all():
        cells = [c.strip() for c in row.locator("mat-cell").all_inner_texts()]
        if len(cells) < 3:
            continue
        assert cells[1], f"购物车行商品名为空，列序可能已变化：{cells}"
        rows.append({"name": cells[1], "quantity": cells[2], "price": cells[3] if len(cells) > 3 else ""})
    return rows


def basket_row_for(page: Page, product_name: str) -> dict[str, str] | None:
    for row in basket_rows(page):
        if row["name"] == product_name:
            return row
    return None
