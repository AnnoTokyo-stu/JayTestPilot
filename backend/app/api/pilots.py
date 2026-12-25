"""Approve and archive fixed Android and TCP scenarios in a synthetic environment."""

from base64 import b64decode
from binascii import Error
from datetime import timedelta
from hashlib import sha256 as checksum
from io import BytesIO
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app import services
from app.api.access import header_token
from app.api.v1 import Db
from app.core.config import get_settings
from app.core.errors import (
    ApprovalRequired,
    Conflict,
    NotFound,
    PermissionDenied,
    TargetNotAuthorized,
    ValidationFailed,
)
from app.core.logging import request_id_var
from app.db import utcnow
from app.flow_compile import canonical, sha256
from app.models import Account, EnvironmentSnapshot, SyntheticPilotRun
from app.security.access import EnterpriseIdentity, authenticate, authorize, current_identity

router = APIRouter(prefix="/synthetic-pilots")
worker_router = APIRouter(prefix="/synthetic-pilot-worker")
TEMPLATE_VERSION = "counter-pilot-v1"
PNG_HEADER = bytes.fromhex("89504e470d0a1a0a")
MAX_SCREENSHOT = 2 * 1024 * 1024


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AppiumPlan(Strict):
    package_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    visual_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    recording: list[Literal["INCREMENTED"]] = Field(min_length=1, max_length=4)


class WechatPlan(AppiumPlan):
    version: str = Field(pattern=r"^[A-Za-z0-9._-]{1,48}$")


class Scenario(Strict):
    protocol_case: Literal["NORMAL", "INVALID", "TIMEOUT", "RECONNECT"] | None = None
    wechat: WechatPlan | None = None
    kind: Literal["ANDROID", "IOS", "TCP", "WECHAT", "WEBSOCKET", "MQTT"]
    appium: AppiumPlan | None = None
    expected_count: Literal[2, 3] = 2
    timeout_seconds: int = Field(default=45, ge=2, le=90)

    @model_validator(mode="after")
    def check_driver(self):
        if self.protocol_case and self.kind not in {"TCP", "WEBSOCKET", "MQTT"}:
            raise ValueError("Invalid protocol")
        if self.kind in {"WEBSOCKET", "MQTT"} and (not self.protocol_case or self.appium):
            raise ValueError("Protocol case required")
        if (self.kind == "WECHAT") != bool(self.wechat) or (self.wechat and self.appium):
            raise ValueError("Invalid WeChat scenario")
        if (self.kind == "IOS" and not self.appium) or (self.kind == "TCP" and self.appium):
            raise ValueError("Invalid Appium scenario")
        return self


class Context(Strict):
    project_id: str = Field(min_length=1, max_length=32)


class Draft(Context):
    environment_id: str = Field(min_length=1, max_length=32)
    scenario: Scenario


class Approval(Context):
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class Completion(Strict):
    events: list[Literal["OPEN", "SUBACK", "TX", "DROP", "RX_OK", "RX_BAD",
                         "UNSUBACK", "DEADLINE", "DRAINED"]] | None = Field(default=None, max_length=12)
    outcome: Literal["OBSERVED", "TIMEOUT", "DRIVER_ERROR", "CANCELLED"]
    observed_count: int | None = Field(default=None, ge=0, le=100)
    elapsed_ms: int = Field(ge=0, le=120_000)
    cleanup: Literal["VERIFIED", "UNCONFIRMED"]
    trace: list[Literal["OPENED", "INCREMENTED", "OBSERVED", "CLEANED"]] = Field(max_length=8)
    device_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    screenshot_b64: str | None = Field(default=None, max_length=(MAX_SCREENSHOT * 4 // 3) + 4)

    @model_validator(mode="after")
    def observed_consistency(self):
        if (self.outcome == "OBSERVED") != (self.observed_count is not None):
            raise ValueError("Only an observed outcome may report a counter value")
        if self.cleanup == "VERIFIED" and self.trace[-1:] != ["CLEANED"]:
            raise ValueError("Verified cleanup requires a completed cleanup step")
        return self


def valid_screenshot(data: bytes) -> bool:
    if len(data) > MAX_SCREENSHOT or not data.startswith(PNG_HEADER) or not data.endswith(
        b"\x00\x00\x00\x00IEND\xaeB\x60\x82"
    ):
        return False
    try:
        with Image.open(BytesIO(data), formats=["PNG"]) as image:
            if image.width * image.height > 12_000_000 or image.is_animated:
                return False
            image.verify()
        with Image.open(BytesIO(data), formats=["PNG"]) as image:
            image.load()
    except (Image.DecompressionBombError, OSError, SyntaxError, ValueError):
        return False
    return True


def require_enabled():
    settings = get_settings()
    if settings.access_mode != "enterprise" or not settings.pilot_enabled:
        raise NotFound("Synthetic pilots are disabled")


def human():
    require_enabled()
    identity = current_identity.get()
    if not isinstance(identity, EnterpriseIdentity):
        raise PermissionDenied("Enterprise human identity required")
    return identity


def worker(request: Request, project_id: str) -> EnterpriseIdentity:
    require_enabled()
    identity = authenticate(header_token(request), audience="runner")
    authorize(identity, "operate", project_id)
    return identity


Worker = Annotated[EnterpriseIdentity, Depends(worker)]


def check_environment(env):
    if not env.enabled or env.base_url.rstrip("/") != "http://sut-a:8001" or "sut-a:8001" not in env.allowed_hosts:
        raise TargetNotAuthorized("Select the approved synthetic SUT A environment")


def fingerprint(snapshot, scenario):
    return sha256(canonical([TEMPLATE_VERSION, snapshot.id, snapshot.environment_version, snapshot.base_url, scenario]))


def verify_snapshot(session, row):
    snapshot = session.get(EnvironmentSnapshot, row.snapshot_id)
    env = services.get_environment(session, snapshot.environment_id, project_id=row.project_id)
    check_environment(env)
    if snapshot.environment_version != env.version or fingerprint(snapshot, row.scenario) != row.digest:
        raise Conflict("Synthetic environment changed; create a new approval")


def load(session, project_id, run_id, *, locked=False):
    query = select(SyntheticPilotRun).where(
        SyntheticPilotRun.project_id == project_id, SyntheticPilotRun.id == run_id,
    )
    row = session.scalar(query.with_for_update() if locked else query)
    if row is None:
        raise NotFound("Synthetic pilot run not found")
    return row


def audit(session, row, action, identity):
    services.audit(session, actor=identity.actor, action=action, resource_type="synthetic_pilot",
                   resource_ref=row.id, project_id=row.project_id, request_id=request_id_var.get(),
                   digest=row.digest, state=row.state)


def output(row):
    return {
        "id": row.id, "state": row.state, "digest": row.digest, "approved_digest": row.approved_digest,
        "scenario": row.scenario, "snapshot_id": row.snapshot_id, "template_version": TEMPLATE_VERSION,
        "cancel_requested": row.cancel_requested, "result": row.result,
    }


def expire(session, row):
    if row.state == "RUNNING" and utcnow() >= row.lease_until:
        row.state = "CANCELLED" if row.cancel_requested else "TIMEOUT"
        row.result = {"reason": "WORKER_LEASE_EXPIRED", "cleanup": "UNCONFIRMED"}
        session.commit()


@router.post("", status_code=201)
def create(session: Db, body: Draft):
    identity = human()
    env = services.get_environment(session, body.environment_id, project_id=body.project_id)
    check_environment(env)
    snapshot = services.snapshot_environment(session, env)
    scenario = body.scenario.model_dump(exclude_none=True)
    row = SyntheticPilotRun(
        id=services.new_id("pilot"), project_id=body.project_id, snapshot_id=snapshot.id,
        scenario=scenario, created_by=identity.account_id, digest=fingerprint(snapshot, scenario),
        state="PENDING_REVIEW",
    )
    session.add(row)
    audit(session, row, "synthetic_pilot.create", identity)
    session.commit()
    return output(row)


@router.post("/{run_id}/approve")
def approve(session: Db, run_id: str, body: Approval):
    identity = human()
    row = load(session, body.project_id, run_id, locked=True)
    if row.created_by == identity.account_id:
        raise PermissionDenied("A separate reviewer is required for the pilot")
    verify_snapshot(session, row)
    if body.digest != row.digest or row.state not in {"PENDING_REVIEW", "APPROVED"}:
        raise ApprovalRequired("Approve the current synthetic pilot digest")
    if row.state == "PENDING_REVIEW":
        row.approved_digest, row.state = row.digest, "APPROVED"
        audit(session, row, "synthetic_pilot.approve", identity)
        session.commit()
    return output(row)


@router.post("/{run_id}/cancel")
def cancel(session: Db, run_id: str, body: Context):
    identity = human()
    row = load(session, body.project_id, run_id, locked=True)
    expire(session, row)
    if row.state in {"PENDING_REVIEW", "APPROVED", "RUNNING"} and not row.cancel_requested:
        row.cancel_requested = True
        if row.state != "RUNNING":
            row.state, row.result = "CANCELLED", {"reason": "CANCELLED_BEFORE_CLAIM", "cleanup": "NOT_STARTED"}
        audit(session, row, "synthetic_pilot.cancel", identity)
        session.commit()
    return output(row)


@router.get("/{run_id}")
def status(session: Db, project_id: str, run_id: str):
    human()
    row = load(session, project_id, run_id, locked=True)
    expire(session, row)
    return output(row)


@router.get("/{run_id}/screenshot")
def screenshot(session: Db, project_id: str, run_id: str):
    human()
    row = load(session, project_id, run_id)
    if row.screenshot is None:
        raise NotFound("No screenshot was archived")
    return Response(row.screenshot, media_type="image/png", headers={
        "Content-Disposition": f'attachment; filename="{row.id}.png"',
        "X-Content-Type-Options": "nosniff",
    })


@worker_router.post("/{run_id}/claim")
def claim(session: Db, project_id: str, run_id: str, identity: Worker):
    services.lock_project(session, project_id)
    session.get(Account, identity.account_id, with_for_update=True)
    row = load(session, project_id, run_id, locked=True)
    if row.state != "APPROVED" or row.approved_digest != row.digest:
        raise ApprovalRequired("A current approval is required for synthetic runner claim")
    verify_snapshot(session, row)
    now = utcnow()
    active = session.scalar(select(SyntheticPilotRun.id).where(
        (SyntheticPilotRun.project_id == project_id) | (SyntheticPilotRun.owner_id == identity.account_id),
        SyntheticPilotRun.state == "RUNNING", SyntheticPilotRun.lease_until > now,
    ).limit(1))
    if active:
        raise Conflict("The project or Worker already has an active pilot run")
    row.state, row.owner_id = "RUNNING", identity.account_id
    row.lease_until = now + timedelta(seconds=row.scenario["timeout_seconds"] + 15)
    audit(session, row, "synthetic_pilot.claim", identity)
    session.commit()
    return output(row)


def owned(session, project_id, run_id, identity):
    row = load(session, project_id, run_id, locked=True)
    if row.owner_id != identity.account_id:
        raise PermissionDenied("Only the owning synthetic runner may update this execution")
    expire(session, row)
    return row


@worker_router.get("/{run_id}/lease")
def lease(session: Db, project_id: str, run_id: str, identity: Worker):
    row = owned(session, project_id, run_id, identity)
    return {"state": row.state, "cancel_requested": row.cancel_requested}


@worker_router.post("/{run_id}/complete")
def complete(session: Db, project_id: str, run_id: str, body: Completion, identity: Worker):
    row = owned(session, project_id, run_id, identity)
    if row.state != "RUNNING":
        return output(row)
    photo = None
    if body.screenshot_b64 is not None:
        try:
            photo = b64decode(body.screenshot_b64, validate=True)
        except Error:
            raise ValidationFailed("Screenshot must be valid base64") from None
        if row.scenario["kind"] not in {"ANDROID", "IOS", "WECHAT"} or not valid_screenshot(photo):
            raise ValidationFailed("Screenshot must be a bounded mobile PNG")
    wechat = row.scenario.get("wechat")
    plan = wechat or row.scenario.get("appium")
    expected = row.scenario["expected_count"]
    case = row.scenario.get("protocol_case")
    mqtt = row.scenario["kind"] == "MQTT"
    opening = ["OPEN", "SUBACK", "TX"] if mqtt else ["OPEN", "TX"]
    sequence = [*opening, "DROP"] if case == "RECONNECT" else []
    sequence.extend(opening)
    if mqtt:
        sequence.append("UNSUBACK")
    verdict = {"INVALID": "RX_BAD", "TIMEOUT": "DEADLINE"}.get(case, "RX_OK")
    sequence.extend([verdict, "DRAINED"])
    if not case and body.events is not None:
        raise ValidationFailed("Unexpected protocol evidence")
    if row.cancel_requested:
        state, reason = "CANCELLED", "CANCELLED"
    elif case and body.cleanup != "VERIFIED":
        state, reason = "FAILED", "CLEANUP_UNCONFIRMED"
    elif case and body.events != sequence:
        state, reason = "FAILED", "INCOMPLETE_REPLAY"
    elif case == "INVALID" and body.outcome == "DRIVER_ERROR" and "RX_BAD" in body.events:
        state, reason = "FAILED", "INVALID_MESSAGE"
    elif body.outcome == "TIMEOUT":
        state, reason = "TIMEOUT", "RUNNER_TIMEOUT"
    elif body.outcome != "OBSERVED":
        state, reason = "FAILED", "DRIVER_ERROR"
    elif case and (case not in {"NORMAL", "RECONNECT"}
                   or body.trace != ["OPENED", "OBSERVED", "CLEANED"] or body.observed_count != 2):
        state, reason = "FAILED", "INCOMPLETE_REPLAY"
    elif wechat and body.device_sha256 != wechat["package_sha256"]:
        state, reason = "FAILED", "BUILD_MISMATCH"
    elif plan and (not photo or not body.device_sha256 or body.trace != [
        "OPENED", *plan["recording"], "OBSERVED", "CLEANED",
    ]):
        state, reason = "FAILED", "INCOMPLETE_REPLAY"
    elif plan and plan.get("visual_sha256") and checksum(photo).hexdigest() != plan["visual_sha256"]:
        state, reason = "FAILED", "VISUAL_MISMATCH"
    elif body.observed_count != expected:
        state, reason = "FAILED", "COUNT_MISMATCH"
    elif body.cleanup != "VERIFIED":
        state, reason = "FAILED", "CLEANUP_UNCONFIRMED"
    else:
        state, reason = "SUCCEEDED", "PASSED"
    evidence = {**body.model_dump(exclude={"screenshot_b64"}), "expected_count": expected, "reason": reason,
                "screenshot_sha256": checksum(photo).hexdigest() if photo else None}
    if case:
        evidence.update(protocol=row.scenario["kind"], protocol_case=case)
    else:
        evidence.pop("events")
    if wechat:
        evidence["version"] = wechat["version"]
    if plan:
        evidence["recording"] = [step for step in body.trace if step == "INCREMENTED"]
        evidence["package_sha256"] = plan["package_sha256"]
    else:
        evidence.pop("device_sha256")
    row.state, row.screenshot, row.result = state, photo, {**evidence, "trace_sha256": sha256(canonical(evidence))}
    audit(session, row, "synthetic_pilot.complete", identity)
    session.commit()
    return output(row)
