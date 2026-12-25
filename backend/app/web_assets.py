"""Live locator evidence, reproducible Web artifacts and digest-bound review."""

import ast
import json
from datetime import timedelta
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app import execution, flow_workflow, prd, services
from app.core.errors import (
    ApprovalRequired,
    Conflict,
    DomainError,
    IdempotencyConflict,
    ValidationFailed,
)
from app.core.ids import new_id
from app.db import utcnow
from app.flow_compile import canonical, sha256
from app.flow_services import REVIEW_WINDOW, SNAPSHOT_FIELDS
from app.models import AgentTask, EnvironmentSnapshot, WebArtifact
from app.schemas import AssetText, TaskCreate
from app.security import scope, targets
from app.task_types import QUEUED, SUCCEEDED
from app.web_locator_render import maintenance_template

ORIGIN = "http://ui-sut:3000"
TEMPLATE = Path(__file__).with_name("web_test.py.tmpl")
DEFAULT_LOCATORS = {
    "email": ("css", "#email"),
    "password": ("css", "#password"),
    "submit": ("css", "#loginButton"),
}
PATHS = {
    "snapshot": "/#/login",
    "locator_guard": "/",
    "register": "/api/Users",
    "login": "/#/login",
    "rejected": "/#/login",
    "search": "/#/search",
    "add": "/#/search",
    "cart": "/#/basket",
}


class Locator(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy: Literal["css", "label", "text", "testid", "role", "placeholder"]
    value: AssetText
    name: AssetText | None = None

    @model_validator(mode="after")
    def validate_name(self):
        if (self.strategy == "role") != (self.name is not None):
            raise ValueError("role candidates require an exact accessible name")
        return self


class SnapshotCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: AssetText
    environment_id: AssetText
    candidates: dict[AssetText, Locator] = Field(default_factory=dict, max_length=10)


class ScriptCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: AssetText
    case_version_id: AssetText
    page_snapshot_id: AssetText
    locator_targets: dict[AssetText, AssetText] = Field(default_factory=dict, max_length=3)


class WebRunCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    timeout_seconds: int = Field(default=75, ge=1, le=300)


def get_asset(session, project_id, asset_id, kind=None):
    asset = prd.scoped(session.get(WebArtifact, asset_id), project_id)
    if kind and asset.kind != kind:
        raise ValidationFailed("unexpected Web asset kind")
    return asset


def _environment(session, project_id, environment_id, *, writes):
    env = services.get_environment(session, environment_id, project_id=project_id)
    scope.assert_environment_usable(env)
    targets.authorize(env, "web", writes=writes)
    scope.assert_dynamic_actions_allowed(writes, env)
    return env


def _render(ir):
    template = TEMPLATE.read_text(encoding="utf-8")
    if ir.get("locator_version") in (1, 2):
        template = maintenance_template(template, ir["locator_version"])
    if ir.get("locator_check", {}).get("preview_version") == 1:
        hook = '"control": identity, "previous": previous, "candidates": candidates,'
        if template.count(hook) != 1:
            raise ValueError("Missing locator preview hook")
        preview = TEMPLATE.with_name("web_preview.py.tmpl").read_text(encoding="utf-8").strip()
        template = template.replace(hook, hook + "\n        " + preview)
    if ir.get("dismiss_version") == 2:
        # Keep already-reviewed scripts byte-identical. New dialogs wait for actionability.
        hook = 'unique(control).dispatch_event("click")'
        if template.count(hook) != 1:
            raise ValueError("Missing dialog dismissal hook")
        template = template.replace(hook, "unique(control).click()")
    if ir.get("scenario") == "SNAPSHOT" and ir["base_url"] != ORIGIN:
        hook = "    url = urlsplit(route.request.url)"
        if template.count(hook) != 1:
            raise ValueError("Missing read-only routing hook")
        guard = ('    if route.request.method not in {"GET", "HEAD", "OPTIONS"}:\n'
                 '        return route.abort()\n')
        template = template.replace(hook, guard + hook)
    script = template.replace("__TEST_IR__", repr(canonical(ir)))
    ast.parse(script)
    return script


def _manifest(asset, snapshot):
    return sha256(
        canonical(
            {
                "id": asset.id,
                **targets.binding(snapshot.base_url.rstrip("/")),
                "ir": asset.ir,
                "script_sha256": asset.script_sha256,
                "environment": snapshot.id,
                "environment_version": snapshot.environment_version,
                "case_version": asset.case_version_id,
                "page_snapshot": asset.page_snapshot_id,
                "expires_at": asset.expires_at.isoformat(),
            }
        )
    )


def _script_time(session, env, case_id):
    # Project writers hold the project lock. A clock adjustment must not revive old approval.
    previous = session.scalar(
        select(WebArtifact.created_at)
        .where(
            WebArtifact.project_id == env.project_id,
            WebArtifact.environment_id == env.id,
            WebArtifact.case_version_id == case_id,
            WebArtifact.kind == "TEST",
        )
        .order_by(WebArtifact.created_at.desc())
        .limit(1)
    )
    now = utcnow()
    return now if previous is None or previous < now else previous + timedelta(microseconds=1)


def _build(session, env, kind, ir, *, case_id=None, page_id=None):
    snapshot = services.snapshot_environment(session, env)
    targets.authorize(env, "web", units=len(ir["steps"]), writes=kind == "TEST")
    ir = {**ir, "dismiss_version": 2, "base_url": env.base_url.rstrip("/")}
    script = _render(ir)
    asset = WebArtifact(
        id=new_id("web"),
        created_at=_script_time(session, env, case_id) if kind == "TEST" else utcnow(),
        project_id=env.project_id,
        environment_id=env.id,
        environment_snapshot_id=snapshot.id,
        kind=kind,
        ir=ir,
        case_version_id=case_id,
        page_snapshot_id=page_id,
        script=script,
        script_sha256=sha256(script),
        expires_at=utcnow() + REVIEW_WINDOW,
    )
    asset.digest = _manifest(asset, snapshot)
    session.add(asset)
    session.flush()
    return asset


def _ir(scenario, keys, **values):
    return {
        "base_url": ORIGIN,
        "scenario": scenario,
        "steps": [
            {
                "key": key,
                "method": "UI",
                "path": PATHS[key],
                "expected_status": None,
                "assertions": [key],
            }
            for key in keys
        ],
        **values,
    }


def _task(session, asset, key, seconds, actor, request_id, *, decision=None):
    task_type = "web_case_run" if decision else "web_snapshot"
    payload = {"digest": asset.digest, "web_artifact_id": asset.id, "timeout_seconds": seconds}
    fingerprint = services.fingerprint(
        TaskCreate(
            project_id=asset.project_id,
            environment_id=asset.environment_id,
            task_type=task_type,
            payload=payload,
        )
    )
    task = AgentTask(
        id=new_id("task"),
        project_id=asset.project_id,
        environment_id=asset.environment_id,
        environment_snapshot_id=asset.environment_snapshot_id,
        web_artifact_id=asset.id,
        task_type=task_type,
        status=QUEUED,
        idempotency_key=key,
        request_fingerprint=fingerprint,
        payload=payload,
        requires_approval=decision is not None,
    )
    execution.persist_task(session, task, decision, actor, request_id, "web_execution.submit")
    session.commit()
    return task


def create_snapshot(session, body, *, actor, request_id):
    services.lock_project(session, body.project_id)
    env = _environment(session, body.project_id, body.environment_id, writes=False)
    defaults = {
        key: {"strategy": strategy, "value": value}
        for key, (strategy, value) in DEFAULT_LOCATORS.items()
    }
    if defaults.keys() & body.candidates.keys():
        raise ValidationFailed("snapshot candidate names collide with built-in targets")
    candidates = {**defaults, **{key: val.model_dump() for key, val in body.candidates.items()}}
    asset = _build(session, env, "SNAPSHOT", _ir("SNAPSHOT", ["snapshot"], candidates=candidates))
    return asset, _task(session, asset, asset.id, 45, actor, request_id)


def _scoped_task(session, asset):
    return session.scalar(select(AgentTask).where(AgentTask.web_artifact_id == asset.id))


def create_script(session, body, *, actor, request_id):
    services.lock_project(session, body.project_id)
    page = get_asset(session, body.project_id, body.page_snapshot_id, "SNAPSHOT")
    if page.ir.get("locator_check"):
        raise ValidationFailed("定位检查证据只能通过原脚本的定位修复入口生成新版本")
    case = prd.current_case(session, body.project_id, body.case_version_id)
    env = _environment(session, body.project_id, page.environment_id, writes=True)
    _validate_fresh(session, page, env)
    if case.review_status != "APPROVED":
        raise ApprovalRequired("Web script generation requires an approved case version")
    if not page.detail or _scoped_task(session, page).status != SUCCEEDED:
        raise Conflict("script requires a completed live Page Snapshot")
    if body.locator_targets.keys() - DEFAULT_LOCATORS.keys():
        raise ValidationFailed("unknown login locator target")
    bindings = {}
    for target in DEFAULT_LOCATORS:
        name = body.locator_targets.get(target, target)
        result = page.detail["candidates"].get(name)
        control = page.detail["candidates"][target]
        if not result or not result["verified"] or result["element"] != control["element"]:
            raise ValidationFailed(
                "login locator must uniquely match its intended control", target=target
            )
        bindings[target] = page.ir["candidates"][name]
    keys = ["register", "login"]
    if case.scenario == "HTTP_READ":
        raise ValidationFailed("只读查询需要生成集合草稿")
    keys += ["search", "add", "cart"] if case.scenario == "CART" else ["rejected"]
    ir = _ir(
        case.scenario,
        keys,
        data=prd.scenario_data(case),
        locators=bindings,
        page_proof=sha256(canonical(page.detail)),
        case_source={"location": case.source_location, "steps": case.steps, "expected": case.expected},
    )
    asset = _build(session, env, "TEST", ir, case_id=case.id, page_id=page.id)
    flow_workflow.start_review(session, asset.id, asset.digest)
    prd._audit(
        session,
        actor,
        request_id,
        body.project_id,
        "web_script.generate",
        asset.id,
        case_version_id=case.id,
        page_snapshot_id=page.id,
    )
    session.commit()
    return asset


def _validate_fresh(session, asset, env):
    snapshot = session.get(EnvironmentSnapshot, asset.environment_snapshot_id)
    if (
        utcnow() >= asset.expires_at
        or env.version != snapshot.environment_version
        or any(getattr(env, key) != getattr(snapshot, key) for key in SNAPSHOT_FIELDS)
        or sha256(asset.script) != asset.script_sha256
        or _manifest(asset, snapshot) != asset.digest
        or _render(asset.ir) != asset.script
    ):
        raise Conflict("Web artifact is stale; generate and review fresh evidence")


def _current_review(session, asset):
    env = _environment(session, asset.project_id, asset.environment_id, writes=asset.kind == "TEST")
    _validate_fresh(session, asset, env)
    if asset.kind == "SNAPSHOT":
        return None
    case = prd.current_case(session, asset.project_id, asset.case_version_id)
    latest = session.scalar(
        select(WebArtifact.id)
        .where(WebArtifact.case_version_id == case.id, WebArtifact.environment_id == env.id)
        .order_by(WebArtifact.created_at.desc(), WebArtifact.id.desc())
        .limit(1)
    )
    page = get_asset(session, asset.project_id, asset.page_snapshot_id, "SNAPSHOT")
    if (
        latest != asset.id
        or not page.detail
        or sha256(canonical(page.detail)) != asset.ir["page_proof"]
    ):
        raise Conflict("Web script has been superseded or its locator evidence changed")
    if asset.ir.get("locator_repair"):
        _validate_fresh(session, page, env)
    values = flow_workflow.review_state(session, asset.id).values
    if values.get("digest") != asset.digest or case.review_status != "APPROVED":
        raise Conflict("Web script no longer matches the reviewed case or digest")
    return values.get("decision")


def review_script(session, project_id, script_id, body, *, actor, request_id):
    services.lock_project(session, project_id)
    asset = get_asset(session, project_id, script_id, "TEST")
    if asset.digest != body.digest:
        raise Conflict("review requires the exact script digest")
    existing = _current_review(session, asset)
    if existing is not None:
        if existing["decision"] == body.decision and existing["note"] == body.note:
            return asset
        raise Conflict("Web script already reviewed")
    decision = {**body.model_dump(), "reviewer": actor, "reviewed_at": utcnow().isoformat()}
    flow_workflow.resume_review(session, asset.id, decision)
    prd._audit(session, actor, request_id, project_id, "web_script.review", asset.id, **decision)
    session.commit()
    return asset


def validate_task(session, project_id, asset_id, digest):
    asset = get_asset(session, project_id, asset_id)
    decision = _current_review(session, asset)
    if asset.digest != digest or (
        asset.kind == "TEST" and (not decision or decision["decision"] != "APPROVE")
    ):
        raise ApprovalRequired(
            "execution requires current approval of the exact Web artifact digest"
        )
    return decision


def submit_run(session, project_id, script_id, body, key, *, actor, request_id):
    if not key.strip() or len(key) > 200:
        raise ValidationFailed("Idempotency-Key must contain 1 to 200 characters")
    services.lock_project(session, project_id)
    asset = get_asset(session, project_id, script_id, "TEST")
    existing = session.scalar(
        select(AgentTask).where(
            AgentTask.project_id == project_id,
            AgentTask.task_type == "web_case_run",
            AgentTask.idempotency_key == key,
        )
    )
    if existing is not None:
        if existing.payload != {
            "digest": body.digest,
            "web_artifact_id": asset.id,
            "timeout_seconds": body.timeout_seconds,
        }:
            raise IdempotencyConflict("idempotency key was already used with a different Web run")
        return existing, False
    if _scoped_task(session, asset):
        raise Conflict("a task already exists for this approved Web script")
    decision = validate_task(session, project_id, asset.id, body.digest)
    return _task(
        session, asset, key, body.timeout_seconds, actor, request_id, decision=decision
    ), True


def asset_out(session, asset):
    result = {
        "id": asset.id,
        "project_id": asset.project_id,
        "environment_id": asset.environment_id,
        "case_version_id": asset.case_version_id,
        "page_snapshot_id": asset.page_snapshot_id,
        "environment_snapshot_id": asset.environment_snapshot_id,
        "detail": asset.detail,
        "ir": asset.ir,
        "script_sha256": asset.script_sha256,
        "digest": asset.digest,
        "expires_at": asset.expires_at,
    }
    task = _scoped_task(session, asset)
    if asset.ir.get("locator_check"):
        result["locator_check"] = asset.ir["locator_check"]
        result["locator_result"] = asset.detail
    if asset.ir.get("locator_repair"):
        result["locator_repair"] = asset.ir["locator_repair"]
    if task is not None:
        result.update(
            task_id=task.id,
            status=task.status,
            reason_code=task.reason_code,
            run_ids=execution.run_ids(session, task.id),
        )
    if asset.kind == "TEST":
        result["decision"] = flow_workflow.review_state(session, asset.id).values.get("decision")
        try:
            decision = _current_review(session, asset)
        except DomainError:
            result["approval_status"] = "STALE"
        else:
            result["approval_status"] = (
                "PENDING_REVIEW"
                if not decision
                else ("APPROVED" if decision["decision"] == "APPROVE" else "REJECTED")
            )
    return result


def snapshot_evidence(logs, asset):
    events = [line[13:] for line in logs.splitlines() if line.startswith(b"JTP_SNAPSHOT ")]
    if len(events) != 1 or len(events[0]) > 16_384:
        return None
    try:
        result = json.loads(events[0])
    except ValueError:
        return None
    if asset.ir.get("locator_check") is not None:
        from app.web_locator import check_evidence

        return check_evidence(result, asset.ir["locator_check"])
    if (
        not isinstance(result, dict)
        or result.keys() != {"url", "controls", "candidates"}
        or result["url"] != asset.ir["base_url"] + PATHS["snapshot"]
        or not isinstance(result["controls"], list)
        or not isinstance(result["candidates"], dict)
        or result["candidates"].keys() != asset.ir["candidates"].keys()
    ):
        return None
    return result
