"""Versioned maintenance checks and locally reviewed Web locator repairs."""

from copy import deepcopy
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from sqlalchemy import select

from app import flow_workflow, prd, services, web_assets
from app.core.errors import ApprovalRequired, Conflict, ValidationFailed
from app.flow_compile import canonical, sha256
from app.models import EnvironmentSnapshot, WebArtifact
from app.schemas import AssetText
from app.task_types import SUCCEEDED

Target = Literal["submit", "add", "email", "password", "login_link"]
CandidateName = Literal["role", "testid", "id"]
DEFAULT_ADD = {"strategy": "role", "value": "button", "name": "Add to Basket"}
DEFAULT_LINK = {"strategy": "role", "value": "link", "name": "Forgot your password?"}
CSS = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160,
                                      pattern=r"^[^\r\n]+$")]
CONTROLS = {
    "submit": {"scope": "#login-form", "anchor": "button[type=submit]", "tag": "button", "role": "button"},
    "add": {"scope": None, "anchor": "button.btn-basket", "tag": "button", "role": "button"},
    "email": {"scope": "#login-form", "anchor": 'input[name$=".email"]', "tag": "input", "role": "textbox"},
    "password": {"scope": "#login-form", "anchor": "input[type=password]", "tag": "input", "role": "textbox"},
    "login_link": {"scope": "#login-form", "anchor": 'a[href="#/forgot-password"]', "tag": "a", "role": "link"},
}


class CheckCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: Target
    baseline_id: AssetText | None = None
    scope: CSS | None = None
    anchor: CSS | None = None


class RepairCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    check_id: AssetText
    candidate: CandidateName
    confirmed: bool = Field(strict=True)


class Match(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    count: int | None = Field(ge=0, le=10000)
    verified: bool


class Candidate(Match):
    binding: web_assets.Locator


class Identity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tag: Literal["button", "input", "a"]
    id: str = Field(max_length=80)
    type: str = Field(max_length=30)
    label: str = Field(max_length=100)
    testid: str = Field(max_length=80)
    text: str = Field(max_length=100)
    semantic: str | None = Field(default=None, max_length=160)


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ancestors: list[str] = Field(max_length=8)
    role: str = Field(max_length=40)
    box: list[float] = Field(min_length=4, max_length=4)


class CheckEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    target: Target
    scope_count: int = Field(ge=0, le=10000)
    control_count: int = Field(ge=0, le=10000)
    control: Identity | None
    preview: Preview | None = None
    previous: Match
    candidates: dict[CandidateName, Candidate]


def check_evidence(data, spec):
    try:
        evidence = CheckEvidence.model_validate(data)
    except ValidationError:
        return None
    if evidence.target != spec["target"]:
        return None
    if evidence.control is not None and (evidence.scope_count, evidence.control_count) != (1, 1):
        return None
    matches = [evidence.previous, *evidence.candidates.values()]
    if any(match.verified and (match.count != 1 or evidence.control is None) for match in matches):
        return None
    normalized = evidence.model_dump()
    if evidence.preview:
        x, y, width, height = evidence.preview.box
        if (not evidence.control or not (0 <= x < x + width <= 1200 and 0 <= y < y + height <= 780)
                or any(len(tag) > 48 for tag in evidence.preview.ancestors)):
            return None
    else:
        normalized.pop("preview", None)
    approved_control = spec.get("approved_control")
    configuration = spec.get("configuration")
    if evidence.control is not None and configuration and evidence.control.tag != configuration["tag"]:
        return None
    if evidence.control is not None and "semantic" not in evidence.control.model_fields_set:
        normalized["control"].pop("semantic")
    same_semantic = not (configuration and approved_control and normalized["control"]
                         and approved_control.get("semantic") is not None
                         and approved_control["semantic"] != normalized["control"].get("semantic"))
    drifted = bool(spec.get("scope_changed")) or (
        approved_control is not None and normalized["control"] != approved_control
    )
    normalized["status"] = (
        "HEALTHY" if evidence.previous.verified and not drifted
        else "REPAIRABLE" if same_semantic and (not configuration or spec.get("confirmed_baseline"))
        and any(candidate.verified for candidate in evidence.candidates.values())
        else "BLOCKED"
    )
    return normalized


def _latest_script(session, script):
    return session.scalar(select(WebArtifact.id).where(
        WebArtifact.kind == "TEST", WebArtifact.project_id == script.project_id,
        WebArtifact.case_version_id == script.case_version_id,
        WebArtifact.environment_id == script.environment_id,
    ).order_by(WebArtifact.created_at.desc(), WebArtifact.id.desc()).limit(1))


def _script_integrity(session, script):
    snapshot = session.get(EnvironmentSnapshot, script.environment_snapshot_id)
    if (sha256(script.script) != script.script_sha256
        or web_assets._manifest(script, snapshot) != script.digest
        or web_assets._render(script.ir) != script.script):
        raise Conflict("原脚本摘要异常，不能用于定位维护")


def _baseline(session, script, body, target, previous):
    if body.baseline_id:
        baseline = web_assets.get_asset(session, script.project_id, body.baseline_id, "SNAPSHOT")
        spec = baseline.ir.get("locator_check") or {}
        if (
            baseline.environment_id != script.environment_id or not baseline.detail
            or baseline.detail.get("status") != "HEALTHY" or spec.get("source_script_id") != script.id
            or spec.get("target") != target or spec.get("previous_locator") != previous
        ):
            raise ValidationFailed("基线必须是同一脚本和控件成功通过的定位检查")
        web_assets._validate_fresh(session, baseline, services.get_environment(session, script.environment_id, project_id=script.project_id))
        return baseline.id, baseline.detail["control"], spec.get("configuration")
    if guard := script.ir.get("locator_guards", {}).get(target):
        return script.page_snapshot_id, guard["control"], guard.get("configuration")
    baseline = web_assets.get_asset(session, script.project_id, script.page_snapshot_id, "SNAPSHOT")
    detail = (baseline.detail or {}).get("candidates", {}).get(target) or {}
    return baseline.id, detail.get("element"), None


def create_check(session, project_id, script_id, body, *, actor, request_id):
    services.lock_project(session, project_id)
    script = web_assets.get_asset(session, project_id, script_id, "TEST")
    _script_integrity(session, script)
    if body.target == "add" and script.ir["scenario"] != "CART":
        raise ValidationFailed("加购按钮只适用于购物车脚本")
    env = web_assets._environment(session, project_id, script.environment_id, writes=False)
    target = body.target
    guard = script.ir.get("locator_guards", {}).get(target)
    previous = guard["binding"] if guard else (
        DEFAULT_ADD if target == "add" else DEFAULT_LINK if target == "login_link"
        else script.ir["locators"][target]
    )
    baseline_id, baseline_control, baseline_config = _baseline(session, script, body, target, previous)
    version = 2 if (target not in {"submit", "add"} or body.scope or body.anchor
                    or baseline_config or script.ir.get("locator_version") == 2) else 1
    spec = {
        "preview_version": 1, "target": target, "previous_locator": previous, "previous_scoped": bool(guard) or target == "add",
        "source_script_id": script.id, "baseline_id": baseline_id, "baseline_control": baseline_control,
        "approved_control": guard["control"] if guard else None,
    }
    if version == 2:
        base_configuration = baseline_config or CONTROLS[target]
        if any(selector and ">>" in selector for selector in (body.scope, body.anchor)):
            raise ValidationFailed("范围与锚点必须是单个 CSS 选择器")
        if body.anchor and (body.baseline_id or guard) and body.anchor != base_configuration["anchor"]:
            raise ValidationFailed("复查应继续使用已确认的目标锚点")
        configuration = {**base_configuration, "scope": body.scope or base_configuration["scope"],
                         "anchor": body.anchor or base_configuration["anchor"]}
        confirmed = bool(body.baseline_id or guard)
        spec.update(configuration=configuration, confirmed_baseline=confirmed,
                    scope_changed=confirmed and configuration["scope"] != base_configuration["scope"],
                    approved_control=baseline_control if confirmed else None)
        if guard and spec["scope_changed"]:
            spec["previous_scope"] = base_configuration["scope"]
    ir = web_assets._ir(
        "SNAPSHOT", ["snapshot"], locator_version=version, locator_check=spec, data=script.ir["data"],
    )
    asset = web_assets._build(session, env, "SNAPSHOT", ir)
    return asset, web_assets._task(session, asset, asset.id, 45, actor, request_id)


def create_repair(session, project_id, script_id, body, *, actor, request_id):
    if not body.confirmed:
        raise ValidationFailed("请先核对目标和候选定位")
    services.lock_project(session, project_id)
    script = web_assets.get_asset(session, project_id, script_id, "TEST")
    check = web_assets.get_asset(session, project_id, body.check_id, "SNAPSHOT")
    spec = check.ir.get("locator_check") or {}
    if spec.get("source_script_id") != script.id or check.environment_id != script.environment_id:
        raise ValidationFailed("定位检查必须属于该脚本及测试环境")
    existing = session.scalar(select(WebArtifact).where(
        WebArtifact.project_id == project_id, WebArtifact.kind == "TEST",
        WebArtifact.page_snapshot_id == check.id,
    ))
    if existing:
        if existing.ir["locator_repair"]["candidate"] == body.candidate:
            return existing
        raise Conflict("该检查已生成脚本，请重新检查后选择新候选")
    env = web_assets._environment(session, project_id, script.environment_id, writes=True)
    web_assets._validate_fresh(session, check, env)
    newer = session.scalar(select(WebArtifact.id).where(
        WebArtifact.project_id == project_id, WebArtifact.kind == "SNAPSHOT",
        WebArtifact.created_at > check.created_at,
        WebArtifact.ir["locator_check"]["source_script_id"].as_string() == script.id,
        WebArtifact.ir["locator_check"]["target"].as_string() == spec["target"],
    ).limit(1))
    if newer:
        raise Conflict("已有更新的定位检查，请重新核对候选")
    _script_integrity(session, script)
    if _latest_script(session, script) != script.id:
        raise Conflict("该脚本已有新版本，请使用最新版本重新检查")
    case = prd.current_case(session, project_id, script.case_version_id)
    if case.review_status != "APPROVED":
        raise ApprovalRequired("定位修复需要已批准的原用例")
    task = web_assets._scoped_task(session, check)
    if not task or task.status != SUCCEEDED or not check.detail or check.detail["status"] != "REPAIRABLE":
        raise Conflict("仅完成且有可靠候选的定位检查可以生成待审脚本")
    candidate = check.detail["candidates"].get(body.candidate)
    if not candidate or candidate["count"] != 1 or not candidate["verified"]:
        raise ValidationFailed("候选必须唯一且已确认命中目标控件")
    target = spec["target"]
    ir = deepcopy(script.ir)
    binding = candidate["binding"]
    guard = {"binding": binding, "control": check.detail["control"]}
    version = check.ir.get("locator_version", 1)
    if version == 2:
        guard["configuration"] = spec["configuration"]
    ir.setdefault("locator_guards", {})[target] = guard
    if target in {"submit", "email", "password"}:
        ir["locators"][target] = binding
    if ir["steps"][0]["key"] != "locator_guard":
        step, = web_assets._ir(ir["scenario"], ["locator_guard"])["steps"]
        ir["steps"].insert(0, step)
    ir.update(
        locator_version=version, page_proof=sha256(canonical(check.detail)),
        locator_repair={
            "source_script_id": script.id, "check_id": check.id, "baseline_id": spec["baseline_id"],
            "candidate": body.candidate, "target": target, "confirmed_by": actor, "previous_locator": spec["previous_locator"],
            "new_locator": binding,
        },
    )
    asset = web_assets._build(session, env, "TEST", ir, case_id=case.id, page_id=check.id)
    flow_workflow.start_review(session, asset.id, asset.digest)
    prd._audit(session, actor, request_id, project_id, "web_script.locator_repair", asset.id,
               source_script_id=script.id, check_id=check.id, target=target)
    session.commit()
    return asset
