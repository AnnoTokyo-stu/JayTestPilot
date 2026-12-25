"""Synthetic data policy checks. Never contact a public provider."""

import logging

import pytest
from pydantic import ValidationError

from app.api.model_execution import Call, Routing, Target, permitted_targets
from app.core.errors import ValidationFailed
from app.core.logging import JsonFormatter, OidcQueryFilter
from app.security.content import model_text, safe_output

GATEWAY = Target(kind="gateway", base_url="https://gateway.invalid", model="test")
LOCAL = Target(kind="local", base_url="http://127.0.0.1:8000", model="test")
BASE = dict(project_id="project", task_id="task", text="synthetic", confirm_model_call=True)


def test_unknown_level_is_not_public():
    for extra in ({}, {"data_level": "other"}):
        with pytest.raises(ValidationError):
            Call(**BASE, **extra)


@pytest.mark.parametrize("level", ["L0", "L1", "L2", "L3"])
def test_credential_markers_never_enter_prompts(level):
    for value in ("cookie: demo", "Bearer probe", '{"api_key":"probe"}', "密码：probe"):
        with pytest.raises(ValidationFailed):
            model_text(value, level)


def test_fallback_cannot_downgrade_data_policy():
    for first, second in ((GATEWAY, LOCAL), (LOCAL, GATEWAY)):
        for configured in (False, True):
            routes = Routing(primary=first, fallback=second, daily_requests=2, allow_redacted_egress=configured)
            for approved in (False, True):
                for level in ("L0", "L1", "L2", "L3"):
                    request = Call(**BASE, data_level=level, approve_redacted_egress=approved)
                    allowed = list(permitted_targets(request, routes))
                    if level == "L0" or (level == "L1" and approved and configured):
                        assert allowed == [first, second]
                    else:
                        assert allowed == ([] if level == "L3" else [LOCAL])
    remote = Target(kind="local", base_url="https://example.invalid", model="test")
    routes = Routing(primary=remote, daily_requests=1)
    assert not list(permitted_targets(Call(**BASE, data_level="L2"), routes))


def test_redaction_in_projections_and_logs():
    assert model_text("a@demo.invalid 13900000000", "L1") == "[email] [phone]"
    assert safe_output({"title": "Token=probe"}) == {"title": "***"}
    record = logging.makeLogRecord({"msg": "password=probe", "extra": {"cookie": "probe"}})
    record.nested = ({"密码": "probe", "API_KEY": "probe"},)
    assert "probe" not in JsonFormatter().format(record)
    record.args = ("client", "GET", "/items?token=probe", "HTTP", 200)
    assert OidcQueryFilter().filter(record)
    assert record.args[2] == "/items"
