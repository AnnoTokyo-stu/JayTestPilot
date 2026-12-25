"""Project-scoped immutable manifests shared by collection and JMX workers."""

import hashlib
import json
import re
from typing import Annotated, Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app import performance, postman, services
from app.api.v1 import Db
from app.core.errors import (
    ApprovalRequired,
    Conflict,
    NotFound,
    ProjectScopeMismatch,
    ValidationFailed,
)
from app.core.logging import request_id_var
from app.models import (
    CompatibilityAsset,
    CompatibilityAttachment,
    CompatibilityRun,
    EnvironmentSnapshot,
    PerformanceRun,
)
from app.native_inputs import NativeInput, inspect_inputs, require
from app.security import targets
from app.security.access import actor

router = APIRouter(prefix="/compatibility-runs")
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Context(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    project_id: str = Field(min_length=1, max_length=32)


class Draft(Context):
    kind: Literal["postman", "jmeter"]
    asset_sha256: Digest
    environment_id: str = Field(min_length=1, max_length=32)
    data_sha256: Digest | None = None
    parameters_sha256: Digest


class Approval(Context):
    digest: Digest
    for_plan: bool = False


class Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    state: Literal["SUCCEEDED", "FAILED", "CANCELLED", "TIMEOUT"]
    attachments: dict[Literal["report", "jtl", "log"], Digest] = Field(min_length=1)


def fingerprint(asset, snapshot, parameters):
    manifest = [
        asset.project_id, asset.id, asset.kind, asset.asset_sha256, snapshot.id,
        snapshot.environment_id, snapshot.environment_version, snapshot.base_url,
        snapshot.allowed_hosts, snapshot.variables, snapshot.secret_refs, parameters,
    ]
    grant = targets.binding(snapshot.base_url.rstrip("/"))
    if grant:
        manifest.append(grant)
    return hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()


def scoped(session, project_id, run_id, *, lock=False):
    row = session.get(CompatibilityRun, run_id, with_for_update=lock, populate_existing=lock)
    if row is None:
        raise NotFound("Compatibility run not found")
    if row.project_id != project_id:
        raise ProjectScopeMismatch("Run belongs to another project")
    return row


def output(row):
    return {
        "run_id": row.id, "project_id": row.project_id, "asset_id": row.asset_id,
        "snapshot_id": row.snapshot_id, "digest": row.digest, "state": row.state,
        "evidence": row.evidence, "cleanup": row.cleanup, "cancel_requested": row.cancel_requested,
        **row.parameters,
    }


def audit(session, row, action):
    services.audit(
        session, actor=actor(), action="compatibility." + action, resource_type="compatibility_run",
        resource_ref=row.id, project_id=row.project_id, request_id=request_id_var.get(),
        digest=row.digest, state=row.state,
    )


@router.post("", status_code=201)
def create(session: Db, data: Draft):
    return save(session, data)


def save(session, data, inputs=None):
    services.lock_project(session, data.project_id)
    env = services.get_environment(session, data.environment_id, project_id=data.project_id)
    if not env.enabled:
        raise Conflict("Environment disabled")
    if inputs:
        checked(inputs, env)
    asset = session.scalar(select(CompatibilityAsset).filter_by(
        project_id=data.project_id, kind=data.kind, asset_sha256=data.asset_sha256,
    ))
    if asset is None:
        asset = CompatibilityAsset(
            id=services.new_id("asset"), project_id=data.project_id,
            kind=data.kind, asset_sha256=data.asset_sha256,
        )
        session.add(asset)
    snapshot = services.snapshot_environment(session, env)
    session.flush()
    parameters = data.model_dump(exclude={"project_id", "environment_id"})
    row = CompatibilityRun(
        id=services.new_id("compat"), project_id=data.project_id, asset_id=asset.id,
        snapshot_id=snapshot.id, parameters=parameters, state="PENDING_REVIEW",
        inputs=inputs.model_dump() if inputs else None,
        digest=fingerprint(asset, snapshot, parameters),
    )
    session.add(row)
    audit(session, row, "create")
    session.commit()
    return output(row)


@router.get("/{run_id}")
def read(session: Db, project_id: str, run_id: str):
    row = scoped(session, project_id, run_id)
    result = {**output(row), "inputs": row.inputs}
    if row.inputs and row.parameters["kind"] == "postman":
        doc = postman.flatten(postman.parse(row.inputs["source"]))
        result["read_only"] = all(item["request"]["method"] in ("GET", "HEAD") for item in doc["item"])
    return result


def validate(session, row):
    asset = session.get(CompatibilityAsset, row.asset_id)
    snapshot = session.get(EnvironmentSnapshot, row.snapshot_id)
    if asset.project_id != row.project_id or snapshot.project_id != row.project_id:
        raise ProjectScopeMismatch("Asset or snapshot belongs to another project")
    env = services.get_environment(session, snapshot.environment_id, project_id=row.project_id)
    if not env.enabled or env.version != snapshot.environment_version:
        raise Conflict("Environment changed; submit a new manifest")
    if targets.lookup(snapshot.base_url.rstrip("/")):
        targets.authorize(env, asset.kind)
    if row.digest != fingerprint(asset, snapshot, row.parameters):
        raise ApprovalRequired("Manifest changed; review required")
    return snapshot


@router.post("/{run_id}/approve")
def approve(session: Db, run_id: str, data: Approval):
    row = scoped(session, data.project_id, run_id, lock=True)
    snapshot = validate(session, row)
    if data.digest != row.digest or row.state not in {"PENDING_REVIEW", "APPROVED"}:
        raise ApprovalRequired("Review the current manifest")
    if data.for_plan:
        if row.state != "PENDING_REVIEW" or not row.inputs or row.parameters["kind"] != "postman":
            raise ApprovalRequired("A new Postman import is required for reusable approval")
        if row.inputs.get("index") is not None:
            raise ValidationFailed("Debug requests cannot be approved for plans")
        if checked(NativeInput.model_validate(row.inputs), snapshot)["writes"]:
            raise ValidationFailed("POST collections require single-use approval")
    if row.state == "PENDING_REVIEW":
        row.state = "PLAN_APPROVED" if data.for_plan else "APPROVED"
        row.approved_digest = data.digest
        audit(session, row, "approve_plan" if data.for_plan else "approve")
        session.commit()
    return output(row)


def claim(session, run_id: str, inputs: Draft):
    """Worker transaction. Supply hashes computed over the actual inputs."""
    row = scoped(session, inputs.project_id, run_id, lock=True)
    snapshot = validate(session, row)
    if row.state not in {"APPROVED", "QUEUED"} or row.approved_digest != row.digest:
        raise ApprovalRequired("Approved run required")
    if inputs.environment_id != snapshot.environment_id or row.parameters != inputs.model_dump(
        exclude={"project_id", "environment_id"}
    ):
        raise ApprovalRequired("Execution inputs differ from the reviewed version")
    row.state = "RUNNING"
    session.flush()
    return snapshot


def finish(session, project_id: str, run_id: str, evidence: Evidence, files: dict[str, bytes]):
    """Bind sanitized, content-addressed attachments in the worker transaction."""
    row = scoped(session, project_id, run_id, lock=True)
    if evidence.attachments != {key: hashlib.sha256(data).hexdigest() for key, data in files.items()}:
        raise Conflict("Attachment digest mismatch")
    payload = evidence.model_dump()
    if row.state == evidence.state and row.evidence == payload:
        return
    if row.state != "RUNNING":
        raise Conflict("Run is not active")
    for kind, data in files.items():
        session.add(CompatibilityAttachment(run_id=run_id, kind=kind, data=data))
    row.state, row.evidence = evidence.state, payload
    session.flush()


@router.get("/{run_id}/attachments/{kind}")
def download(session: Db, project_id: str, run_id: str, kind: Literal["report", "jtl", "log"]):
    row = scoped(session, project_id, run_id)
    attachment = session.get(CompatibilityAttachment, (run_id, kind))
    if not attachment or not row.evidence:
        raise NotFound("Attachment not found")
    if hashlib.sha256(attachment.data).hexdigest() != row.evidence["attachments"].get(kind):
        raise Conflict("Attachment integrity check failed")
    return Response(attachment.data, media_type="application/octet-stream", headers={
        "Content-Disposition": f'attachment; filename="{run_id}-{kind}"',
        "Cache-Control": "no-store",
    })


def checked(data, env):
    entries, payload = inspect_inputs(data, env)
    for entry in entries:
        if entry["status"] == "UNSUPPORTED" or (entry["status"] != "READY" and (
            data.index is None or entry["index"] == data.index
        )):
            raise ValidationFailed(entry["reason"])
    if data.kind == "jmeter":
        performance.check_target(env, "jmeter")
        payload["expected"] = entries[0]["samples"]
    return payload


@router.post("/preflight")
def preflight(session: Db, data: NativeInput):
    env = services.get_environment(session, data.environment_id, project_id=data.project_id)
    try:
        entries, _ = inspect_inputs(data, env)
    except ValidationFailed as exc:
        status = "CONFIG_REQUIRED" if any(k in str(exc) for k in ("绑定", "配置", "选择")) else "UNSUPPORTED"
        entries = [{"name": data.kind, "status": status, "reason": str(exc)}]
    return {"entries": entries, "manifest": data.manifest()}


@router.post("/import", status_code=201)
def submit(session: Db, data: NativeInput):
    return save(session, Draft(**data.manifest()), data)


@router.get("")
def history(session: Db, project_id: str, kind: Literal["postman", "jmeter"]):
    rows = session.scalars(select(CompatibilityRun).where(
        CompatibilityRun.project_id == project_id, CompatibilityRun.parameters["kind"].as_string() == kind,
        CompatibilityRun.inputs.is_not(None),
    ).order_by(CompatibilityRun.created_at.desc()).limit(50))
    return [output(row) for row in rows if row.inputs]


@router.post("/{run_id}/start", status_code=202)
def start(session: Db, run_id: str, data: Context):
    from app.workers.native_jobs import dispatch

    services.lock_project(session, data.project_id)
    row = scoped(session, data.project_id, run_id, lock=True)
    if not row.inputs:
        raise Conflict("Import an executable version first")
    if row.state in {"QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED", "TIMEOUT"}:
        return output(row)
    if row.state != "APPROVED" or row.approved_digest != row.digest:
        raise ApprovalRequired("Review the current version")
    snapshot = validate(session, row)
    inputs = NativeInput.model_validate(row.inputs)
    env = services.get_environment(session, snapshot.environment_id, project_id=data.project_id)
    checked(inputs, env)
    if inputs.kind == "jmeter":
        active = ("QUEUED", "RUNNING")
        if session.scalar(select(PerformanceRun.id).where(
            PerformanceRun.project_id == data.project_id, PerformanceRun.state.in_(active),
        ).limit(1)) or session.scalar(select(CompatibilityRun.id).where(
            CompatibilityRun.project_id == data.project_id, CompatibilityRun.state.in_(active),
            CompatibilityRun.parameters["kind"].as_string() == "jmeter",
        ).limit(1)):
            raise Conflict("Another performance run is active in this project")
    row.state = "QUEUED"
    audit(session, row, "start")
    session.commit()
    dispatch(run_id)
    return output(row)


@router.post("/{run_id}/cancel")
def cancel(session: Db, run_id: str, data: Context):
    row = scoped(session, data.project_id, run_id, lock=True)
    if row.state in {"PENDING_REVIEW", "APPROVED", "PLAN_APPROVED", "QUEUED", "RUNNING"}:
        row.cancel_requested = True
        if row.state != "RUNNING":
            row.state, row.cleanup = "CANCELLED", "NOT_STARTED"
        audit(session, row, "cancel")
        session.commit()
    return output(row)


class Generate(Context):
    task_id: str
    source: str = Field(max_length=250000)
    confirm_model_call: Literal[True]


@router.post("/generate")
def generate(session: Db, data: Generate):
    from app.api.model_execution import Call, invoke

    try:
        doc = postman.draft_input(data.source)
        items = doc["item"]
        require(0 < len(items) <= 50, "需要 1–50 个请求")
        paths = [item["request"]["url"].split("?")[0] for item in items]
        require(all(re.fullmatch(r"[\w{}/.-]{1,100}", path) for path in paths), "仅允许脱敏的相对路径")
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise ValidationFailed("请提供 OpenAPI JSON 或集合") from None
    methods = [item["request"]["method"] for item in items]
    require(all(m in ("GET", "HEAD", "POST") for m in methods), "不支持的请求方法")
    prompt = ('Return a JSON array ordering each index once. Each entry has index, status and case. '
              'For a dependency add "extract":{"field":"sku","as":"found"} on the producer only '
              'if a later path uses {{found}}. Do not generate code. Indexed methods and paths: '
              + json.dumps(list(enumerate(zip(methods, paths, strict=True))), ensure_ascii=False))
    result = invoke(session, Call(project_id=data.project_id, task_id=data.task_id,
                                  text=prompt, data_level="L2", confirm_model_call=True), services.new_id("draft"))
    try:
        doc = postman.compose_draft(doc, postman.parse(result["answer"]))
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        raise ValidationFailed("模型未返回有效草稿") from None
    return {"source": json.dumps(doc, ensure_ascii=False, indent=2), "invocation": result["id"]}
