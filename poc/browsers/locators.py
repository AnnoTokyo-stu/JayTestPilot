"""Generate deterministic candidates from a snapshot and check them against the live page."""

from typing import Literal

from playwright.sync_api import Locator, Page
from pydantic import BaseModel, ConfigDict, Field

from browsers.snapshot import Element, PageSnapshot


class LocatorSpec(BaseModel, frozen=True):
    model_config = ConfigDict(extra="forbid")

    strategy: Literal["testid", "role", "label", "placeholder", "text", "css"]
    value: str = Field(min_length=1)
    name: str = ""
    product: str = ""


class Target(BaseModel):
    key: str
    names: tuple[str, ...]
    tag: str
    product: str = ""
    parent_id: str = ""


class Candidate(BaseModel):
    locator: LocatorSpec
    match_count: int
    visible: bool | None
    enabled: bool | None
    matched_element_ids: list[str]
    score: int


class Recommendation(BaseModel):
    target: str
    candidates: list[Candidate]
    recommended: LocatorSpec | None
    review_required: bool


def product_card(page: Page, name: str) -> Locator:
    return page.locator("app-product.product").filter(has=page.get_by_text(name, exact=True))


def make_locator(page: Page, spec: LocatorSpec) -> Locator:
    scope = product_card(page, spec.product) if spec.product else page
    match spec.strategy:
        case "testid":
            return scope.get_by_test_id(spec.value)
        case "role":
            return scope.get_by_role(spec.value, name=spec.name, exact=True)
        case "label":
            return scope.get_by_label(spec.value, exact=True)
        case "placeholder":
            return scope.get_by_placeholder(spec.value, exact=True)
        case "text":
            return scope.get_by_text(spec.value, exact=True)
        case "css":
            if spec.value == "app-product.product" and spec.name:
                return product_card(page, spec.name)
            return scope.locator(spec.value)


def element_names(element: Element) -> set[str]:
    return {
        value.casefold()
        for value in (
            element.accessible_name, element.label, element.placeholder,
            element.text, element.testid, element.attributes.get("id", ""),
        )
        if value
    }


def strategies(element: Element, product: str) -> list[tuple[LocatorSpec, int]]:
    proposals = []
    if element.testid:
        proposals.append((LocatorSpec(strategy="testid", value=element.testid, product=product), 100))
    if element.role and element.accessible_name:
        proposals.append((LocatorSpec(
            strategy="role", value=element.role, name=element.accessible_name, product=product
        ), 90))
    if element.label:
        proposals.append((LocatorSpec(strategy="label", value=element.label, product=product), 85))
    if element.placeholder:
        proposals.append((LocatorSpec(
            strategy="placeholder", value=element.placeholder, product=product
        ), 75))
    stable_id = element.attributes.get("id", "")
    if stable_id in {"email", "password", "loginButton", "navbarAccount"}:
        proposals.append((LocatorSpec(strategy="css", value=f"#{stable_id}", product=product), 65))
    if element.tag == "input" and element.nearest_parent_id == "searchQuery":
        proposals.append((LocatorSpec(strategy="css", value="#searchQuery input"), 65))
        proposals.append((LocatorSpec(strategy="role", value="textbox"), 60))
    if element.text and element.tag in {"a", "button"}:
        proposals.append((LocatorSpec(strategy="text", value=element.text, product=product), 55))
    return proposals


def recommend(page: Page, snapshot: PageSnapshot, target: Target) -> Recommendation:
    names = {value.casefold() for value in target.names}
    matching = [
        element for element in snapshot.elements if element.tag == target.tag
        and (element_names(element) & names or element.nearest_parent_id == (target.parent_id or None) or (
            target.tag == "app-product" and element.text.casefold().startswith(f"{target.product.casefold()} ")
        ))
    ]
    proposals = {
        spec: score
        for element in matching
        for spec, score in strategies(element, target.product)
    }
    if target.tag == "app-product" and matching:
        proposals[LocatorSpec(strategy="css", value="app-product.product", name=target.product)] = 80
        proposals[LocatorSpec(strategy="text", value=target.product)] = 55

    candidates = []
    for spec, score in proposals.items():
        locator = make_locator(page, spec)
        count = locator.count()
        matched = [
            element.element_id for element in matching
            if count and locator.and_(page.locator(element.dom_path)).count() == 1
        ]
        candidates.append(Candidate(
            locator=spec,
            match_count=count,
            visible=locator.is_visible() if count == 1 else None,
            enabled=locator.is_enabled() if count == 1 else None,
            matched_element_ids=matched,
            score=score,
        ))
    candidates.sort(key=lambda item: item.score, reverse=True)
    eligible = [
        item for item in candidates
        if item.match_count == 1 and item.visible and item.enabled and item.matched_element_ids
    ]
    distinct_matches = {item.matched_element_ids[0] for item in eligible}
    selected = eligible[0].locator if len(distinct_matches) == 1 else None
    return Recommendation(
        target=target.key, candidates=candidates, recommended=selected, review_required=selected is None
    )
