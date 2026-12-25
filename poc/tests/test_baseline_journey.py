"""POC-03：人工编写的 Playwright + Pytest 基线（不依赖任何 AI 能力）。

场景来源：《阶段 0 技术验证实施计划 V0.3》3.1 节统一场景
登录 → 搜索商品 → 加入购物车 → 验证购物车。

设计要点：
- 断言落在业务结果上（登录态、搜索结果、购物车行），而不是"点击成功"；
- 关键交互用语义定位，唯一性由 `expect(...).to_have_count(1)` 保证；
- SUT 数据在每次运行前重置（见 scripts/with_sut.sh --fresh），避免购物车跨运行累积。
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Page, expect

from browsers import ui

pytestmark = pytest.mark.requires_sut

PRODUCT_NAME = "Apple Juice (1000ml)"
SEARCH_TERM = "apple"


def test_full_journey_login_search_add_to_basket(page: Page, credentials: ui.Credentials) -> None:
    """UI-01 ~ UI-08：完整主流程。"""
    # UI-01 打开首页
    ui.open_home(page)
    expect(page).to_have_url(re.compile(rf"^{re.escape(ui.base_url().rstrip('/'))}/(?:#/(?:search)?)?$"))

    # UI-02 ~ UI-04 登录，并以账号菜单显示邮箱作为登录成功的确定性证据
    ui.login(page, credentials)

    # UI-05 搜索，URL 必须带上查询串，结果页必须渲染出商品
    ui.search_products(page, SEARCH_TERM)
    names = ui.product_names(page)
    assert names, "搜索结果为空，无法继续验证加购"
    assert any("apple" in name.lower() for name in names), f"结果与关键词不匹配：{names}"
    assert PRODUCT_NAME in names, f"目标商品不在结果中：{names}"

    # UI-06 ~ UI-07 选择商品并加入购物车（按钮定位以商品名称为锚点，唯一匹配）
    ui.add_to_basket_by_name(page, PRODUCT_NAME)

    # UI-08 验证购物车：目标商品必须在，且数量为本次刚加入的 1 件
    ui.open_basket(page)
    row = ui.basket_row_for(page, PRODUCT_NAME)
    assert row is not None, f"购物车中没有目标商品，实际行：{ui.basket_rows(page)}"
    assert row["quantity"] == "1", f"数量不符合预期：{row}"


def test_login_rejected_with_wrong_password(page: Page, credentials: ui.Credentials) -> None:
    """负向用例：错误密码不得进入登录态。"""
    ui.open_home(page)

    ui.open_login(page)
    page.locator("#email").fill(credentials.email)
    page.locator("#password").fill(credentials.password + "-invalid")
    page.locator("#loginButton").click()

    # 业务断言一：仍停留在登录页，没有跳转到登录后的搜索页
    expect(page.get_by_text("Invalid email or password.", exact=True)).to_be_visible()
    expect(page).to_have_url(re.compile(r"#/login$"))

    # 业务断言二：账号菜单仍显示未登录状态
    ui.expect_logged_out(page)
    expect(page.get_by_role("menuitem").filter(has_text=credentials.email)).to_have_count(0)
