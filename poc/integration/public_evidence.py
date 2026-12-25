"""Project only the reviewed, public login controls to the Harness adapter."""

import json
from pathlib import Path

from pydantic import TypeAdapter

from browsers.locators import LocatorSpec, Recommendation
from browsers.snapshot import PageSnapshot

CONTROLS = {
    "email": ("email", "input", "textbox", "Text field for the login email", "Email"),
    "password": ("password", "input", None, "Text field for the login password", "Password"),
    "login_button": ("loginButton", "button", "button", "Login", ""),
}
ALLOWED_LOCATORS = {
    "email": {
        LocatorSpec(strategy="role", value="textbox", name="Text field for the login email"),
        LocatorSpec(strategy="label", value="Email"),
        LocatorSpec(strategy="css", value="#email"),
    },
    "password": {
        LocatorSpec(strategy="label", value="Password"),
        LocatorSpec(strategy="css", value="#password"),
    },
    "login_button": {
        LocatorSpec(strategy="role", value="button", name="Login"),
        LocatorSpec(strategy="css", value="#loginButton"),
        LocatorSpec(strategy="text", value="exit_to_app Log in"),
    },
}
SUMMARY = TypeAdapter(list[Recommendation])


def snapshot(benchmark: Path) -> dict:
    stored = PageSnapshot.model_validate_json((benchmark / "snapshot/1_login.json").read_text("utf-8"))
    if (
        stored.run_id != benchmark.name or stored.title != "OWASP Juice Shop"
        or stored.url != "http://127.0.0.1:3000/#/login"
    ):
        raise ValueError("Snapshot is outside the reviewed public fixture")
    elements = []
    for target, (dom_id, tag, role, name, label) in CONTROLS.items():
        matches = [item for item in stored.elements if item.attributes.get("id") == dom_id]
        if len(matches) != 1:
            raise ValueError("Snapshot is missing a unique public login control")
        item = matches[0]
        if (item.tag, item.role, item.accessible_name, item.label) != (tag, role, name, label):
            raise ValueError("Snapshot control differs from its reviewed public metadata")
        elements.append({
            "target": target, "tag": tag, "role": role, "accessible_name": name, "label": label,
            "visible": item.visible, "enabled": item.enabled,
        })
    return {"run_id": benchmark.name, "url": stored.url, "title": stored.title, "elements": elements}


def locators(benchmark: Path, target: str) -> dict:
    stored = SUMMARY.validate_json((benchmark / "locator-round-1.json").read_text("utf-8"))
    entry = next((item for item in stored if item.target == target), None)
    allowed = ALLOWED_LOCATORS[target]
    if entry is None or entry.recommended not in allowed or entry.review_required:
        raise ValueError("Locator recommendation is outside the reviewed public fixture")
    selected = [item for item in entry.candidates if item.locator in allowed]
    if not any(
        item.locator == entry.recommended and item.match_count == 1 and item.visible and item.enabled
        for item in selected
    ):
        raise ValueError("Public locator recommendation was not verified")
    recommendation = entry.model_dump(include={"recommended", "review_required"})
    recommendation["target"] = target
    recommendation["candidates"] = [
        item.model_dump(include={"locator", "match_count", "visible", "enabled", "score"})
        for item in selected
    ]
    return {"run_id": benchmark.name, "recommendation": recommendation}


def run_counts(path: Path) -> dict[str, int]:
    summary = json.loads(path.read_text("utf-8"))
    counts = {key: summary[key] for key in ("passed", "failed")}
    if any(type(value) is not int or value < 0 for value in counts.values()):
        raise ValueError("Run summary contains invalid result counts")
    return counts
