"""Capture the main document's visible interactive elements."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from playwright.sync_api import Page
from pydantic import BaseModel, ConfigDict

CAPTURE = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")


class Element(BaseModel):
    model_config = ConfigDict(extra="forbid")

    element_id: str
    tag: str
    role: str | None
    accessible_name: str
    text: str
    label: str
    placeholder: str
    testid: str
    visible: bool
    enabled: bool
    attributes: dict[str, str]
    ancestors: list[str]
    nearest_parent_id: str
    dom_path: str


class PageSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = 1
    project: Literal["JayTestPilot"] = "JayTestPilot"
    run_id: str
    page_id: str
    captured_at: datetime
    url: str
    title: str
    elements: list[Element]


def capture(page: Page, run_id: str, page_id: str) -> PageSnapshot:
    return PageSnapshot(
        run_id=run_id,
        page_id=page_id,
        captured_at=datetime.now(UTC),
        url=page.url,
        title=page.title(),
        elements=page.evaluate(CAPTURE),
    )
