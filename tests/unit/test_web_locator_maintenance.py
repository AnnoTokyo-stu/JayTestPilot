from copy import deepcopy

from app import web_assets
from app.flow_compile import canonical
from app.web_locator import check_evidence

IDENTITY = {"tag": "button", "id": "new-submit", "type": "submit", "label": "Login",
            "testid": "", "text": "Log in"}
ROLE = {"strategy": "role", "value": "button", "name": "Login"}


def test_locator_evidence_requires_identity_and_unique_matches():
    evidence = {
        "target": "submit", "scope_count": 1, "control_count": 1, "control": IDENTITY,
        "previous": {"count": 1, "verified": True},
        "candidates": {"role": {"count": 1, "verified": True, "binding": ROLE}},
    }
    assert check_evidence(evidence, {"target": "submit"})["status"] == "HEALTHY"
    approval = {"target": "submit", "approved_control": {**IDENTITY, "id": "old-submit"}}
    assert check_evidence(evidence, approval)["status"] == "REPAIRABLE"
    invalid = deepcopy(evidence)
    invalid["candidates"]["role"]["count"] = 2
    assert check_evidence(invalid, approval) is None
    assert check_evidence(evidence, {"target": "add"}) is None
    invalid["candidates"]["role"]["verified"] = False
    invalid["previous"]["verified"] = False
    assert check_evidence(invalid, approval)["status"] == "BLOCKED"


def test_versioned_renderer_preserves_existing_artifact_bytes():
    classic = web_assets._ir("SNAPSHOT", ["snapshot"], candidates={})
    original = web_assets.TEMPLATE.read_text(encoding="utf-8").replace("__TEST_IR__", repr(canonical(classic)))
    assert web_assets._render(classic) == original
    maintenance = {**classic, "locator_version": 1, "locator_check": {"target": "submit"}}
    compiled = web_assets._render(maintenance)
    assert "LOCATOR_STALE" in compiled and "check_approved_locators(page)" in compiled
    assert web_assets._render(classic) == original
    current = web_assets._render({**classic, "dismiss_version": 2})
    assert "unique(control).click()" in current
    assert web_assets._render(classic) == original


def test_script_creation_orders_equal_and_reversed_clocks(monkeypatch):
    from datetime import timedelta
    from types import SimpleNamespace
    from unittest.mock import Mock

    previous = web_assets.utcnow()
    session = Mock()
    session.scalar.return_value = previous
    env = SimpleNamespace(project_id="project", id="env")
    for skew in (0, 5):
        monkeypatch.setattr(web_assets, "utcnow", lambda skew=skew: previous - timedelta(seconds=skew))
        assert web_assets._script_time(session, env, "case") > previous


def test_preview_bounds_and_legacy_render():
    approved = {"target": "submit"}
    evidence = {
        "target": "submit", "scope_count": 1, "control_count": 1, "control": IDENTITY,
        "previous": {"count": 0, "verified": False},
        "candidates": {"role": {"count": 1, "verified": True, "binding": ROLE}},
        "preview": {"role": "button", "ancestors": ["main"], "box": [10, 20, 80, 40]},
    }
    assert check_evidence(evidence, approved)["status"] == "REPAIRABLE"
    for box in ([0, 1, 0, 20], [-1, 1, 2, 2], [1199, 700, 30, 50], [20, 780, 1, 2]):
        evidence["preview"]["box"] = box
        assert check_evidence(evidence, approved) is None
    for revision in (1, 2):
        ir = web_assets._ir("SNAPSHOT", ["snapshot"], locator_version=revision, locator_check=approved)
        prior = web_assets._render(ir)
        assert "getBoundingClientRect" not in prior
        updated = {**ir, "locator_check": {**approved, "preview_version": 1}}
        assert "getBoundingClientRect" in web_assets._render(updated)
        assert web_assets._render(ir) == prior


def test_locator_expiry_and_confirmation(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    import pytest
    from pydantic import ValidationError

    from app.core.errors import Conflict, ValidationFailed
    from app.web_locator import RepairCreate, create_repair

    deadline = datetime(2026, 12, 14, tzinfo=UTC)
    monkeypatch.setattr(web_assets, "utcnow", lambda: deadline)
    session = SimpleNamespace(get=lambda *args: None)
    check = SimpleNamespace(environment_snapshot_id="snapshot", expires_at=deadline)
    with pytest.raises(Conflict, match="stale"):
        web_assets._validate_fresh(session, check, None)
    with pytest.raises(ValidationError):
        RepairCreate(check_id="snapshot", candidate="id", confirmed=1)
    body = RepairCreate(check_id="snapshot", candidate="id", confirmed=False)
    with pytest.raises(ValidationFailed):
        create_repair(session, "project", "script", body, actor="reviewer", request_id=None)
