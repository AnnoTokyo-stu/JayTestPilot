"""Versioned API flows and manual approval, without dispatching formal executions."""

from datetime import UTC, timedelta
from urllib.parse import urlsplit

import requests
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import flow_workflow, services, shared_fixtures
from app.core.errors import Conflict, DomainError, NotFound, ProjectScopeMismatch, ValidationFailed
from app.core.ids import new_id
from app.db import utcnow
from app.flow_compile import canonical, compile_flow, render_script, sha256, validate_draft_values
from app.flow_contract import FlowCreate, Issue, PreflightCreate, PreflightOut, ReviewCreate
from app.models import (
    ApiBusinessFlow,
    ApiOperation,
    ApiSpec,
    Environment,
    EnvironmentSnapshot,
    PreflightRun,
)
from app.security import scope, targets
from app.security.secrets import redact, reject_plaintext_in_variables

REVIEW_WINDOW = timedelta(minutes=30)
SNAPSHOT_FIELDS = ("base_url", "allowed_hosts", "variables", "secret_refs", "allow_dynamic_actions")


def _scoped(asset, project_id):
    if asset is None:
        raise NotFound("flow asset not found")
    if asset.project_id != project_id:
        raise ProjectScopeMismatch("flow asset does not belong to project", project_id=project_id)
    return asset


def _latest_revision(session: Session, project_id: str, name: str) -> int:
    return (
        session.scalar(
            select(func.max(ApiBusinessFlow.revision)).where(
                ApiBusinessFlow.project_id == project_id,
                ApiBusinessFlow.name == name,
            )
        )
        or 0
    )


def create_flow(session: Session, data: FlowCreate, *, actor: str, request_id: str | None):
    services.lock_project(session, data.project_id)
    reject_plaintext_in_variables(data.fixtures)
    if redact(data.fixtures) != data.fixtures:
        raise ValidationFailed("flow fixtures cannot contain sensitive fields")
    for step in data.steps:
        operation = _scoped(session.get(ApiOperation, step.operation_id), data.project_id)
        validate_draft_values(operation, session.get(ApiSpec, operation.api_spec_id).document, step)
    fields = data.model_dump(mode="json")
    flow = ApiBusinessFlow(
        id=new_id("flow"),
        revision=_latest_revision(session, data.project_id, data.name) + 1,
        **fields,
    )
    session.add(flow)
    services.audit(
        session,
        actor=actor,
        request_id=request_id,
        action="api_flow.create",
        resource_type="api_flow",
        resource_ref=flow.id,
        project_id=flow.project_id,
        revision=flow.revision,
    )
    session.commit()
    return flow


def get_flow(session: Session, project_id: str, flow_id: str) -> ApiBusinessFlow:
    return _scoped(session.get(ApiBusinessFlow, flow_id), project_id)


def _check_environment(environment: Environment) -> None:
    scope.assert_environment_usable(environment)
    try:
        base = urlsplit(environment.base_url)
        if (
            not base.hostname
            or base.username is not None
            or base.password is not None
            or base.query
            or base.fragment
        ):
            raise ValueError
        if base.port == 0:
            raise ValueError
        if "\\" in environment.base_url or any(c.isspace() for c in environment.base_url):
            raise ValueError
    except ValueError as exc:
        raise ValidationFailed("environment requires a plain absolute HTTP base URL") from exc
    scope.assert_targets_allowed([environment.base_url], environment)


def _probe_connectivity(environment: Environment) -> bool:
    # Probe one fixed read-only contract endpoint. Do not follow redirects or read response bodies.
    url = environment.base_url.rstrip("/") + "/openapi.json"
    try:
        with requests.Session() as client:
            client.trust_env = False
            with client.get(url, timeout=3, allow_redirects=False, stream=True) as response:
                return response.status_code == 200
    except requests.RequestException:
        return False


def _manifest(run: PreflightRun, snapshot: EnvironmentSnapshot) -> str:
    return sha256(
        canonical(
            {
                "preflight_id": run.id,
                **targets.binding(snapshot.base_url.rstrip("/")),
                "snapshot_id": snapshot.id,
                "mode": run.mode,
                "snapshot": {key: getattr(snapshot, key) for key in SNAPSHOT_FIELDS},
                "environment_version": snapshot.environment_version,
                "ir": run.ir,
                "script_sha256": run.script_sha256,
                "expires_at": run.expires_at.astimezone(UTC).isoformat(),
                **({"fixture_bindings": run.fixture_bindings} if run.fixture_bindings else {}),
            }
        )
    )


def _issue(code: str, message: str, details: dict | None = None) -> list[dict]:
    return [Issue(code=code, message=message, details=details or {}).model_dump()]


def run_preflight(session: Session, data: PreflightCreate, *, actor: str, request_id: str | None):
    flow = get_flow(session, data.project_id, data.flow_id)
    environment = services.get_environment(session, data.environment_id, project_id=data.project_id)
    fixture_values, bindings = shared_fixtures.resolve(session, flow, data.fixture_bindings)
    snapshot = services.snapshot_environment(session, environment)
    session.flush()
    run = PreflightRun(
        id=new_id("pre"),
        project_id=data.project_id,
        flow_id=flow.id,
        environment_id=environment.id,
        environment_snapshot_id=snapshot.id,
        mode=data.mode,
        fixture_bindings=bindings or None,
        status="BLOCKED",
        issues=[],
        expires_at=utcnow() + REVIEW_WINDOW,
    )
    try:
        _check_environment(environment)
        if flow.revision != _latest_revision(session, flow.project_id, flow.name):
            raise Conflict("preflight requires the latest flow revision")
    except DomainError as exc:
        # Store a safe error summary rather than arbitrary environment URLs or authorization data.
        run.issues = _issue(exc.code, exc.message)
    else:
        if data.mode == "CONNECTIVITY" and not data.authorize_connectivity:
            run.issues = _issue(
                "CONNECTIVITY_NOT_AUTHORIZED", "connectivity probe requires explicit authorization"
            )
        else:
            _compile_preflight(session, flow, environment, snapshot, run, fixture_values)
    session.add(run)
    if run.status == "PASSED":
        flow_workflow.start_review(session, run.id, run.digest)
    services.audit(
        session,
        actor=actor,
        request_id=request_id,
        action="api_preflight.run",
        resource_type="preflight",
        resource_ref=run.id,
        project_id=run.project_id,
        status=run.status,
        mode=run.mode,
    )
    session.commit()
    return get_preflight(session, data.project_id, run.id)


def _compile_preflight(session, flow, environment, snapshot, run, fixture_values):
    try:
        ir = compile_flow(session, flow, environment, fixture_values=fixture_values)
        if targets.lookup(ir.base_url):
            targets.authorize(environment, "api", units=len(ir.steps),
                              writes=any(step.method not in {"GET", "HEAD", "OPTIONS"} for step in ir.steps))
        script = render_script(ir)
    except DomainError as exc:
        run.status = "FAILED"
        run.issues = _issue(exc.code, exc.message, exc.details)
        return
    if run.mode == "CONNECTIVITY" and not _probe_connectivity(environment):
        run.issues = _issue(
            "CONNECTIVITY_FAILED", "the authorized contract endpoint is unavailable"
        )
        return
    run.status = "PASSED"
    run.ir = ir.model_dump(mode="json")
    run.script = script
    run.script_sha256 = sha256(script)
    run.digest = _manifest(run, snapshot)


def _proof_current(session: Session, run: PreflightRun, *, lock: bool = False) -> bool:
    flow = session.get(ApiBusinessFlow, run.flow_id)
    snapshot = session.get(EnvironmentSnapshot, run.environment_snapshot_id)
    environment = session.get(Environment, run.environment_id, with_for_update=lock)
    return (
        utcnow() < run.expires_at
        and environment.enabled
        and flow.revision == _latest_revision(session, flow.project_id, flow.name)
        and environment.version == snapshot.environment_version
        and all(getattr(environment, key) == getattr(snapshot, key) for key in SNAPSHOT_FIELDS)
        and run.script_sha256 == sha256(run.script)
        and run.digest == _manifest(run, snapshot)
    )


def get_preflight(session: Session, project_id: str, preflight_id: str) -> PreflightOut:
    run = _scoped(session.get(PreflightRun, preflight_id), project_id)
    result = PreflightOut.model_validate(run)
    if run.status == "PASSED":
        values = flow_workflow.review_state(session, run.id).values
        result.decision = values.get("decision")
        if values.get("digest") != run.digest or not _proof_current(session, run):
            result.approval_status = "STALE"
        elif result.decision:
            result.approval_status = (
                "APPROVED" if result.decision["decision"] == "APPROVE" else "REJECTED"
            )
        else:
            result.approval_status = "PENDING_REVIEW"
    return result


def get_script(session: Session, project_id: str, preflight_id: str) -> tuple[str, str]:
    run = _scoped(session.get(PreflightRun, preflight_id), project_id)
    if run.script is None or run.script_sha256 != sha256(run.script):
        raise Conflict("reviewable script artifact is unavailable")
    return run.script, run.script_sha256


def review_preflight(
    session: Session,
    project_id: str,
    preflight_id: str,
    data: ReviewCreate,
    *,
    actor: str,
    request_id: str | None,
):
    services.lock_project(session, project_id)
    run = _scoped(session.get(PreflightRun, preflight_id), project_id)
    if (
        run.status != "PASSED"
        or data.digest != run.digest
        or not _proof_current(session, run, lock=True)
    ):
        raise Conflict(
            "preflight evidence is stale or does not match the requested approval digest"
        )
    state = flow_workflow.review_state(session, run.id)
    if state.values.get("digest") != data.digest:
        raise Conflict("approval checkpoint does not match the review digest")
    existing = state.values.get("decision")
    if existing is not None:
        if existing["decision"] == data.decision and existing["note"] == data.note:
            return get_preflight(session, project_id, preflight_id)
        raise Conflict("preflight already reviewed")
    decision = {**data.model_dump(), "reviewer": actor, "reviewed_at": utcnow().isoformat()}
    flow_workflow.resume_review(session, run.id, decision)
    services.audit(
        session,
        actor=actor,
        request_id=request_id,
        action="api_preflight.review",
        resource_type="preflight",
        resource_ref=run.id,
        project_id=project_id,
        decision=data.decision,
        digest=data.digest,
    )
    session.commit()
    return get_preflight(session, project_id, preflight_id)
