"""Render the maintenance variant without changing existing Web artifact bytes."""

from pathlib import Path

HELPERS = Path(__file__).with_name("web_locator.py.tmpl")
SCOPED_HELPERS = Path(__file__).with_name("web_locator_v2.py.tmpl")

_HOOKS = {
    "def test_approved_web_artifact():": None,
    '"snapshot": lambda: snapshot(page),': '"snapshot": lambda: locator_snapshot(page),\n'
    '            "locator_guard": lambda: check_approved_locators(page),',
    'key: unique(locate(page, bindings[key])) for key in ("email", "password", "submit")': 'key: (repaired_control(page, "submit") if key == "submit" and "submit" in IR.get("locator_guards", {})\n'
    '              else unique(locate(page, bindings[key]))) for key in ("email", "password", "submit")',
    '    expect(controls["submit"]).to_have_attribute("id", "loginButton")': '    if "submit" not in IR.get("locator_guards", {}):\n'
    '        expect(controls["submit"]).to_have_attribute("id", "loginButton")',
    '    unique(card.get_by_role("button", name="Add to Basket", exact=True)).click()': '    if "add" in IR.get("locator_guards", {}):\n'
    '        repaired_control(page, "add").click()\n'
    "    else:\n"
    '        unique(card.get_by_role("button", name="Add to Basket", exact=True)).click()',
    'except (AssertionError, BrowserError):\n                    event(ordinal, "FAILED", started, "UI_ASSERTION_FAILED")': "except (AssertionError, BrowserError) as exc:\n"
    '                    event(ordinal, "FAILED", started, getattr(exc, "reason_code", "UI_ASSERTION_FAILED"))',
}


_SCOPED_HOOKS = {
    'repaired_control(page, "submit") if key == "submit" and "submit" in IR.get("locator_guards", {})':
        'repaired_control(page, key) if key in IR.get("locator_guards", {})',
    '    expect(controls["email"]).to_have_attribute("id", "email")': '    if "email" not in IR.get("locator_guards", {}):\n'
    '        expect(controls["email"]).to_have_attribute("id", "email")',
    '    expect(controls["password"]).to_have_attribute("id", "password")': '    if "password" not in IR.get("locator_guards", {}):\n'
    '        expect(controls["password"]).to_have_attribute("id", "password")',
    "def locator_scope(page, target):": "def legacy_locator_scope(page, target):",
    "identity = control_fingerprint(intended)": "identity = versioned_fingerprint(intended, target)",
    "intended if visible else None)": "intended if identity is not None else None)",
    '    previous_root = root if check["previous_scoped"] else page': '    previous_root = root if check["previous_scoped"] else page\n'
    '    if "previous_scope" in check:\n'
    '        old_scope = check["previous_scope"]\n'
    '        previous_root = page.locator("css=" + old_scope) if old_scope else product_card(page)',
    "for name, binding in locator_candidates(identity):": "for name, binding in versioned_candidates(identity, target):",
}


def maintenance_template(source: str, version: int = 1) -> str:
    for hook, replacement in _HOOKS.items():
        if source.count(hook) != 1:
            raise ValueError(f"expected one Locator rendering hook: {hook}")
        if replacement is None:
            replacement = HELPERS.read_text(encoding="utf-8") + "\n\n" + hook
        source = source.replace(hook, replacement, 1)
    if version == 2:
        for hook, replacement in _SCOPED_HOOKS.items():
            if hook not in source:
                raise ValueError(f"missing scoped Locator rendering hook: {hook}")
            source = source.replace(hook, replacement)
        source = source.replace(
            "def test_approved_web_artifact():",
            SCOPED_HELPERS.read_text(encoding="utf-8") + "\n\ndef test_approved_web_artifact():",
            1,
        )
    return source
