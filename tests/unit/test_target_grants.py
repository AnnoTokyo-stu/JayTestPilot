"""Deployment grants must survive approval and revalidation on workers."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app import performance
from app.api.compatibility import fingerprint
from app.core.config import get_settings
from app.core.errors import TargetNotAuthorized
from app.security import targets

ORIGIN = "http://pilot-library:8010"


@pytest.fixture
def grant(monkeypatch):
    def install(**changes):
        record = dict(project_id="library", environment_id="env", environment_version=3,
                      revision=2, network="books", engines=["api", "postman", "performance"],
                      expires_at=(datetime.now(UTC) + timedelta(days=1)).isoformat(), max_units=4)
        record.update(changes)
        monkeypatch.setenv("JayTestPilot_TARGET_GRANTS", json.dumps({ORIGIN: record}))
        get_settings.cache_clear()

    install()
    yield install
    get_settings.cache_clear()


def snapshot(**changes):
    values = dict(project_id="library", id="snap", environment_id="env", environment_version=3,
                  base_url=ORIGIN, allowed_hosts=["pilot-library:8010"], allow_dynamic_actions=True,
                  variables={}, secret_refs={})
    return SimpleNamespace(**{**values, **changes})


@pytest.mark.parametrize("changes", [
    {"project_id": "other"}, {"environment_id": "different"}, {"environment_version": 4},
    {"allowed_hosts": []}, {"enabled": False}, {"base_url": "http://pilot-parking:8010"},
])
def test_grant_scope(grant, changes):
    with pytest.raises(TargetNotAuthorized):
        targets.authorize(snapshot(**changes), "api")


def test_per_engine_limits_and_write_approval(grant):
    env = snapshot()
    targets.authorize(env, "api", units=4)
    assert targets.network(ORIGIN) == "books"
    for engine, options in (("web", {}), ("jmeter", {}), ("api", {"writes": True}),
                            ("postman", {"units": 5})):
        with pytest.raises(TargetNotAuthorized):
            targets.authorize(env, engine, **options)
    grant(writes=True, credential_env="JTP_PILOT_BOOKS")
    targets.authorize(env, "api", writes=True)
    assert targets.credential(ORIGIN) == "JTP_PILOT_BOOKS"
    with pytest.raises(TargetNotAuthorized):
        targets.authorize(snapshot(allow_dynamic_actions=False), "api", writes=True)
    grant(expires_at="2020-01-01T00:00:00Z")
    with pytest.raises(TargetNotAuthorized):
        targets.authorize(env, "api")
    with pytest.raises(TargetNotAuthorized):
        targets.network(ORIGIN)


def test_revision_invalidates_manifests_and_rate_quota(grant):
    env = snapshot()
    asset = SimpleNamespace(id="a", project_id="library", asset_sha256="digest", kind="postman")
    scenario = {"rate": 2, "seconds": 2}
    native = fingerprint(asset, env, {})
    perf = performance.fingerprint(env, scenario)
    grant(revision=3, network="books-v3")
    assert native != fingerprint(asset, env, {})
    assert perf != performance.fingerprint(env, scenario)
    with pytest.raises(TargetNotAuthorized):
        performance.fingerprint(env, {"rate": 3, "seconds": 2})
    grant(credential_env="POSTGRES_PASSWORD")
    with pytest.raises(TargetNotAuthorized):
        targets.authorize(env, "api")


def test_pilot_snapshot_routes_are_read_only():
    from urllib.parse import urlsplit

    from app import web_assets

    for options in ({}, {"locator_version": 2}):
        script = web_assets._render({**web_assets._ir("SNAPSHOT", ["snapshot"], **options),
                                     "base_url": ORIGIN})
        scope = {"urlsplit": urlsplit, "ORIGIN": ORIGIN}
        route_code = script[script.index("def _route("):script.index("def test_approved_web_artifact(")]
        exec(route_code, scope)
        for method, origin, allowed in (("GET", ORIGIN, True), ("POST", ORIGIN, False),
                                        ("DELETE", ORIGIN, False), ("GET", targets.WEB, False)):
            events = []
            scope["_route"](SimpleNamespace(request=SimpleNamespace(method=method, url=origin + "/"),
                                            abort=lambda events=events: events.append(False),
                                            continue_=lambda events=events: events.append(True)))
            assert events == [allowed]
