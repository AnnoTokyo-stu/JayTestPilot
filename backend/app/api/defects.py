"""Triage and human-reviewed duplicate links for failed runs."""

import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache
from typing import Annotated, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints, TypeAdapter
from sqlalchemy import select

from app import execution, services
from app.api.ci_builds import allowed_link
from app.api.v1 import Db
from app.core.config import get_settings
from app.core.errors import Conflict, NotFound, ProjectScopeMismatch, ValidationFailed
from app.core.logging import request_id_var
from app.db import utcnow
from app.models import Account, DefectCandidate
from app.security.access import actor, enterprise_identity
from app.security.upstream import UpstreamError, endpoint, json_request

router = APIRouter(prefix="/defects")
Id = Annotated[str, Field(min_length=1, max_length=32)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class CandidateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: Id
    run_id: Id
    step_id: Id | None = None
    title: Title


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: Id
    decision: Literal["CONFIRMED", "EXCLUDED", "DUPLICATE"]
    note: Note
    duplicate_of: Id | None = None


class IssueLink(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: Id
    url: str | None = Field(max_length=1000)


def normalize(value: str) -> str:
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", value).casefold()))


def match_basis(first: dict, other: dict, title: str, other_title: str) -> tuple[int, list[str]]:
    fields = {"reason": ("reason", 3), "asset": ("asset", 4),
              "step": ("step", 4), "assertion": ("assertion", 3)}
    matches = {key: weight for key, (field, weight) in fields.items()
               if first.get(field) and first[field] == other.get(field)}
    text_a, text_b = normalize(title), normalize(other_title)
    if text_a and text_b and SequenceMatcher(None, text_a, text_b).ratio() >= 0.72:
        matches["title"] = 3
    return sum(matches.values()), list(matches)


def candidate_out(row: DefectCandidate) -> dict:
    return {
        "id": row.id, "project_id": row.project_id, "run_id": row.run_id,
        "step_id": row.step_id or None, "title": row.title, "state": row.state,
        "review_note": row.review_note, "duplicate_of": row.duplicate_of,
        "issue_url": row.issue_url, "reason": row.fingerprint.get("reason"),
        "created_at": row.created_at,
        "lifecycle": row.lifecycle or ({"status": "OPEN"} if row.state == "CONFIRMED" else {}),
        "external_issue": {key: value for key, value in row.external_issue.items() if key != "connector"},
    }


def scoped(session: Db, project_id: str, defect_id: str) -> DefectCandidate:
    row = session.get(DefectCandidate, defect_id)
    if not row:
        raise NotFound("Defect candidate not found")
    if row.project_id != project_id:
        raise ProjectScopeMismatch("Defect candidate belongs to another project")
    return row


def audit(session: Db, row: DefectCandidate, action: str, **details) -> None:
    services.audit(
        session, actor=actor(), action=action, resource_type="defect_candidate",
        resource_ref=row.id, project_id=row.project_id, request_id=request_id_var.get(),
        run_id=row.run_id, state=row.state, duplicate_of=row.duplicate_of, **details,
    )


@router.post("")
def create(session: Db, data: CandidateCreate):
    services.lock_project(session, data.project_id)
    run = execution.get_result(session, data.project_id, data.run_id)
    if run["status"] not in {"FAILED", "TIMEOUT"}:
        raise Conflict("Only failed or timed out runs can be triaged")
    failed = [step for step in run["steps"] if step["status"] == "FAILED"]
    step = next((step for step in failed if step["step_id"] == data.step_id), None)
    if data.step_id and step is None:
        raise ValidationFailed("Select a failed step from this run")
    if step is None and failed:
        step = failed[0]
    step = step or {}
    step_id = step.get("step_id", "")
    existing = session.scalar(select(DefectCandidate).where(
        DefectCandidate.project_id == data.project_id, DefectCandidate.run_id == data.run_id,
        DefectCandidate.step_id == step_id,
    ))
    if existing:
        return candidate_out(existing)
    step_key = step.get("key")
    fingerprint = {
        "reason": step.get("reason_code") or run.get("reason_code"),
        "asset": run.get("case_version_id") or run.get("web_artifact_id"),
        "step": normalize(step_key) if isinstance(step_key, str) else None,
        "assertion": step.get("expected_status"),
    }
    row = DefectCandidate(
        id=services.new_id("def"), project_id=data.project_id, run_id=data.run_id,
        step_id=step_id, title=data.title, state="PENDING", fingerprint=fingerprint,
    )
    session.add(row)
    audit(session, row, "defect.create")
    session.commit()
    return candidate_out(row)


@router.get("")
def candidates(
    session: Db, project_id: str, page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    run_id: str | None = None,
):
    services.get_project(session, project_id)
    query = select(DefectCandidate).where(DefectCandidate.project_id == project_id)
    if run_id:
        query = query.where(DefectCandidate.run_id == run_id)
    rows = list(session.scalars(query.order_by(DefectCandidate.created_at.desc(), DefectCandidate.id)
        .offset((page - 1) * 25).limit(26)))
    return {"items": [candidate_out(row) for row in rows[:25]], "has_more": len(rows) > 25}


@router.get("/{defect_id}/similar")
def similar(session: Db, project_id: str, defect_id: str):
    current = scoped(session, project_id, defect_id)
    rows = session.scalars(select(DefectCandidate)
        .where(DefectCandidate.project_id == project_id, DefectCandidate.id != defect_id,
               DefectCandidate.state.in_(("PENDING", "CONFIRMED")))
        .order_by(DefectCandidate.created_at.desc(), DefectCandidate.id).limit(1000))
    scored = []
    for row in rows:
        score, basis = match_basis(current.fingerprint, row.fingerprint, current.title, row.title)
        if score >= 6:
            scored.append((score, row.created_at, row.id, basis, row))
    scored.sort(key=lambda item: item[:3], reverse=True)
    return {"items": [{**candidate_out(row), "basis": basis}
                      for _, _, _, basis, row in scored[:3]]}


@router.post("/{defect_id}/review")
def review(session: Db, defect_id: str, data: Review):
    services.lock_project(session, data.project_id)
    row = scoped(session, data.project_id, defect_id)
    if row.state != "PENDING":
        if (row.state, row.review_note, row.duplicate_of) == (
            data.decision, data.note, data.duplicate_of,
        ):
            return candidate_out(row)
        raise Conflict("Defect candidate has already been reviewed")
    if (data.decision == "DUPLICATE") != bool(data.duplicate_of):
        raise ValidationFailed("A duplicate decision requires a confirmed defect")
    if data.duplicate_of:
        target = scoped(session, data.project_id, data.duplicate_of)
        if target.state != "CONFIRMED":
            raise Conflict("Duplicate target must be a confirmed defect")
    row.state, row.review_note, row.duplicate_of = data.decision, data.note, data.duplicate_of
    audit(session, row, "defect.review")
    session.commit()
    return candidate_out(row)


@router.put("/{defect_id}/issue")
def issue(session: Db, defect_id: str, data: IssueLink):
    services.lock_project(session, data.project_id)
    row = scoped(session, data.project_id, defect_id)
    if row.state != "CONFIRMED":
        raise Conflict("Only confirmed defects can be linked to a work item")
    if data.url:
        hosts = get_settings().defect_issue_hosts.lower().split()
        if not any(allowed_link(data.url, host) for host in hosts):
            raise ValidationFailed("Use an approved HTTPS issue tracker")
        parsed = urlsplit(data.url)
        if parsed.query or parsed.fragment or parsed.path in {"", "/"}:
            raise ValidationFailed("Use the canonical issue link")
    if row.external_issue and row.issue_url != data.url:
        raise Conflict("The linked work item is managed by its connector")
    if row.issue_url != data.url:
        row.issue_url = data.url
        audit(session, row, "defect.issue")
        session.commit()
    return candidate_out(row)


@router.get("/{defect_id}/draft")
def draft(session: Db, project_id: str, defect_id: str):
    row = scoped(session, project_id, defect_id)
    if row.state != "CONFIRMED":
        raise Conflict("Draft export requires a confirmed defect")
    run = execution.get_result(session, project_id, row.run_id)
    content = candidate_out(row)
    content["created_at"] = row.created_at.isoformat()
    content.update(evidence=run["evidence"], attachments=run.get("attachments", []))
    return JSONResponse(content, headers={
        "Content-Disposition": f'attachment; filename="{row.id}.json"',
    })


class Workflow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: Id
    revision: int = Field(ge=0)
    status: Literal["OPEN", "IN_PROGRESS", "RESOLVED"]
    owner_id: Id | None = None
    note: Note


class CloseDefect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: Id
    revision: int = Field(ge=0)
    verification_run_id: Id
    note: Note


class PublishDefect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: Id
    confirm_external: Literal[True]


class SyncDefect(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: Id


class Connector(BaseModel):
    base_url: str
    token: SecretStr
    issue_host: str


@lru_cache(maxsize=8)
def connectors(raw: str):
    return TypeAdapter(dict[str, Connector]).validate_json(raw or "{}")


def locked_confirmed(session, project_id, defect_id):
    row = session.get(DefectCandidate, defect_id, with_for_update=True)
    if row is None:
        raise NotFound("Defect candidate not found")
    if row.project_id != project_id:
        raise ProjectScopeMismatch("Defect candidate belongs to another project")
    if row.state != "CONFIRMED":
        raise Conflict("The defect must be confirmed before tracking it")
    return row


def update_lifecycle(session, row, revision, status, owner_id, note, **details):
    if revision != row.lifecycle.get("revision", 0):
        raise Conflict("The defect changed; reload its current revision")
    row.lifecycle = {
        "status": status, "owner_id": owner_id, "revision": revision + 1, "last_note": note,
        "updated_at": utcnow().isoformat(), **details,
    }
    audit(session, row, "defect.lifecycle", **row.lifecycle)
    session.commit()
    return candidate_out(row)


@router.put("/{defect_id}/lifecycle")
def lifecycle(session: Db, defect_id: str, data: Workflow):
    row = locked_confirmed(session, data.project_id, defect_id)
    if row.lifecycle.get("status") == "CLOSED":
        raise Conflict("The defect is already closed")
    if data.owner_id:
        account = session.get(Account, data.owner_id)
        if not account or not account.enabled or account.kind != "human" or (
            data.project_id not in enterprise_identity(session, account.token_sha256, "human").project_roles
        ):
            raise ValidationFailed("Owner must have access to the project")
    if data.status != "OPEN" and data.owner_id is None:
        raise ValidationFailed("An active or resolved defect requires an owner")
    allowed = {"OPEN": {"OPEN", "IN_PROGRESS"}, "IN_PROGRESS": {"IN_PROGRESS", "RESOLVED", "OPEN"},
               "RESOLVED": {"RESOLVED", "IN_PROGRESS"}}
    if data.status not in allowed[row.lifecycle.get("status", "OPEN")]:
        raise Conflict("This defect transition is unavailable")
    return update_lifecycle(session, row, data.revision, data.status, data.owner_id, data.note)


@router.post("/{defect_id}/close")
def close_defect(session: Db, defect_id: str, data: CloseDefect):
    row = locked_confirmed(session, data.project_id, defect_id)
    if row.lifecycle.get("status") != "RESOLVED":
        raise Conflict("A defect must be resolved before closing")
    verification = execution.get_result(session, data.project_id, data.verification_run_id)
    if verification["status"] != "SUCCEEDED":
        raise ValidationFailed("Closure requires a successful verification run")
    return update_lifecycle(session, row, data.revision, "CLOSED", row.lifecycle["owner_id"], data.note,
                            verification_run_id=data.verification_run_id)


def update_external(session, row, method):
    try:
        connector = connectors(get_settings().defect_connectors.get_secret_value()).get(row.project_id)
        if connector is None:
            raise ValidationFailed("No work item connector is configured for this project")
        endpoint(connector.base_url)
        if row.external_issue and row.external_issue["connector"] != connector.base_url:
            raise Conflict("The connector origin changed; reconcile the existing work item first")
        if method == "PUT" and not row.external_issue and row.issue_url:
            raise Conflict("The defect already has a manually linked work item")
        destination = connector.base_url.rstrip("/") + "/issues/" + row.id
        kwargs = {"json": {"title": row.title}} if method == "PUT" else {}
        result = json_request(method, destination, headers={
            "Authorization": "Bearer " + connector.token.get_secret_value(),
            "Idempotency-Key": row.id,
        }, **kwargs)
        issue_id, url, version, status = (result[key] for key in ("id", "url", "version", "status"))
        if (not isinstance(issue_id, str) or not 1 <= len(issue_id) <= 180 or not isinstance(url, str)
            or len(url) > 1000 or not allowed_link(url, connector.issue_host)
            or type(version) is not int or version < 0 or status not in {"OPEN", "IN_PROGRESS", "CLOSED"}):
            raise ValueError("Invalid work item receipt")
        if row.external_issue:
            if issue_id != row.external_issue["id"]:
                raise Conflict("The connector returned a conflicting work item ID")
            if version <= row.external_issue["version"]:
                return candidate_out(row)
    except (KeyError, TypeError, ValueError, UpstreamError):
        audit(session, row, "defect.external.failure", method=method)
        session.commit()
        raise Conflict("Work item synchronization failed; retry with the same defect") from None
    row.external_issue = {"connector": connector.base_url, "id": issue_id, "version": version, "status": status}
    row.issue_url = url
    audit(session, row, "defect.external.reconciled", external_id=issue_id, external_status=status, version=version)
    session.commit()
    return candidate_out(row)


@router.post("/{defect_id}/publish")
def publish_defect(session: Db, defect_id: str, data: PublishDefect):
    row = locked_confirmed(session, data.project_id, defect_id)
    if row.external_issue:
        return candidate_out(row)
    return update_external(session, row, "PUT")


@router.post("/{defect_id}/sync")
def sync_defect(session: Db, defect_id: str, data: SyncDefect):
    row = locked_confirmed(session, data.project_id, defect_id)
    if not row.external_issue:
        raise Conflict("Publish the work item before synchronizing it")
    return update_external(session, row, "GET")
