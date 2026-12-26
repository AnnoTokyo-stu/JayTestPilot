"""P6-22 keeps unapproved dashboard entries out of the active set."""

import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parents[1] / "frontend/src/app"
PREVIEW = {
    "api.collections", "ai.agent", "ext.app", "ext.jmeter", "ext.perf",
    "ext.protocols", "ext.defects", "ext.multiagent",
}
PLANNED = {"ext.mini"}


def check_registry(source, router):
    rows = source.split("export const MODULES:")[1].split("export const MODULE_BY_ROUTE")[0]
    entries = re.findall(r"\bid: '([^']+)'.*?\broute: '([^']+)'.*?\bstatus: '([^']+)'", rows, re.S)
    ids = {key for key, _, _ in entries}
    pages = set(re.findall(r"^\s*'([^']+)': \w+Page,", router, re.M))
    assert len(ids) == len(entries) == len({route for _, route, _ in entries}) == 36
    assert pages == ids - PLANNED
    for key, _, status in entries:
        expected = "PLANNED" if key in PLANNED else "PREVIEW" if key in PREVIEW else "ACTIVE"
        assert status == expected, key


def test_dashboard_registry_and_false_activation():
    source = (APP / "modules.ts").read_text(encoding="utf-8")
    router = (APP / "router.tsx").read_text(encoding="utf-8")
    check_registry(source, router)
    for key in PREVIEW | PLANNED:
        prefix, entry = source.split(f"id: '{key}'", 1)
        wrong = re.sub(r"status: '\w+'", "status: 'ACTIVE'", entry, count=1)
        with pytest.raises(AssertionError, match=re.escape(key)):
            check_registry(prefix + f"id: '{key}'" + wrong, router)


def test_menu_groups_and_unavailable_entries():
    source = (APP / "modules.ts").read_text(encoding="utf-8")
    groups, entries = source.split("export const MODULES:")
    registered = re.findall(r"\bid: '([^']+)', title: '[^']+', icon:", groups)
    mapping = dict(re.findall(r"\bid: '([^']+)'.*?\bgroup: '([^']+)'", entries, re.S))
    assert len(set(registered)) == len(registered)
    assert set(mapping.values()) == set(registered)
    assert mapping["ext.multiagent"] == mapping["ai.evaluation"] == "ai"
    assert mapping["ext.defects"] == mapping["exec.trends"] == "exec"
    assert mapping["ext.perf"] == mapping["ext.jmeter"] == "performance"
    assert mapping["api.collections"] == "api"
    assert "['ACTIVE', 'PREVIEW'].includes(module.status)" in source
    assert "STATUS_LABEL" not in source
