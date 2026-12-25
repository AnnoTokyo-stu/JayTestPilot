"""Exercise the eight phase-0 targets in fresh Juice Shop browser contexts."""

import csv
import json
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from browsers import ui
from browsers.locators import Recommendation, Target, recommend
from browsers.snapshot import PageSnapshot, capture

pytestmark = pytest.mark.requires_sut
PRODUCT = "Apple Juice (1000ml)"

LOGIN_TARGETS = (
    Target(key="login_button", tag="button", names=("Log in", "Login", "loginButton")),
    Target(key="email", tag="input", names=("Email",)),
    Target(key="password", tag="input", names=("Password",)),
)
SEARCH_BUTTON = Target(key="search_button", tag="button", names=("Open search", "Click to search"))
RESULT_TARGETS = (
    Target(key="product_card", tag="app-product", names=(PRODUCT,), product=PRODUCT),
    Target(key="add_to_basket", tag="button", names=("Add to Basket",), product=PRODUCT),
    Target(key="basket", tag="button", names=("Show the shopping cart",)),
)


def write_results(path: Path, round_number: int, results: list[Recommendation]) -> None:
    columns = (
        "round", "target", "locator", "match_count", "visible", "enabled", "score",
        "semantic_match", "selected", "review_required",
    )
    write_header = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        if write_header:
            writer.writeheader()
        for result in results:
            for item in result.candidates:
                writer.writerow({
                    "round": round_number,
                    "target": result.target,
                    "locator": item.locator.model_dump_json(),
                    "match_count": item.match_count,
                    "visible": item.visible,
                    "enabled": item.enabled,
                    "score": item.score,
                    "semantic_match": bool(item.matched_element_ids),
                    "selected": item.locator == result.recommended,
                    "review_required": result.review_required,
                })


@pytest.mark.parametrize("round_number", range(1, 6))
def test_snapshot_and_locator_benchmark(
    page: Page, credentials: ui.Credentials, run_dir: Path, round_number: int
) -> None:
    snapshots = run_dir / "snapshot"
    snapshots.mkdir(exist_ok=True)

    def save_snapshot(stage: str) -> PageSnapshot:
        snapshot = capture(page, run_dir.name, f"{round_number}_{stage}")
        (snapshots / f"{snapshot.page_id}.json").write_text(
            snapshot.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        return snapshot

    ui.open_home(page)
    ui.open_login(page)
    page.locator("#email").fill(credentials.email)
    page.locator("#password").fill(credentials.password)
    expect(page.locator("#loginButton")).to_be_enabled()
    login = save_snapshot("login")
    repeated = save_snapshot("login_repeat")
    results = [recommend(page, login, target) for target in LOGIN_TARGETS]

    page.locator("#loginButton").click()
    ui.expect_logged_in(page, credentials.email)
    home = save_snapshot("after_login")
    results.append(recommend(page, home, SEARCH_BUTTON))
    search_input = ui.open_search(page)
    expanded = save_snapshot("search_open")
    results.append(recommend(page, expanded, Target(
        key="search_input", tag="input", names=("Search", "Search products"), parent_id="searchQuery"
    )))
    ui.search_products(page, "apple", search_input)
    products = save_snapshot("search_results")
    results.extend(recommend(page, products, target) for target in RESULT_TARGETS)
    ambiguous = recommend(page, products, Target(
        key="unscoped_add", tag="button", names=("Add to Basket",)
    ))

    (run_dir / f"locator-round-{round_number}.json").write_text(
        json.dumps([item.model_dump() for item in [*results, ambiguous]], indent=2) + "\n",
        encoding="utf-8",
    )
    write_results(run_dir / "locator-results.csv", round_number, [*results, ambiguous])
    assert login.title == "OWASP Juice Shop"
    assert login.url.endswith("#/login")
    stable_ids = {"email", "password", "loginButton"}
    stable_elements = [
        {
            elem.attributes["id"]: elem.model_dump(exclude={"element_id", "dom_path"})
            for elem in snapshot.elements if elem.attributes.get("id") in stable_ids
        }
        for snapshot in (login, repeated)
    ]
    assert stable_elements[0].keys() == stable_ids
    assert stable_elements[0] == stable_elements[1]
    assert all(result.recommended for result in results), [
        result.target for result in results if result.review_required
    ]
    assert ambiguous.review_required and ambiguous.recommended is None
    assert any(item.match_count > 1 for item in ambiguous.candidates)
