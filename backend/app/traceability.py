"""Compare case versions and report coverage from the current project assets."""

from collections import defaultdict

from sqlalchemy import func, select

from app import prd, services, web_assets
from app.core.errors import DomainError, ValidationFailed
from app.db import utcnow
from app.flow_compile import canonical
from app.models import (
    AgentTask,
    DocumentRequirement,
    ExecutionRun,
    ProjectDocument,
    TestCaseVersion,
    WebArtifact,
)
from app.security.secrets import redact
from app.task_types import SUCCEEDED, TERMINAL


def case_diff(session, project_id, version_id, compare_to):
    before = prd.scoped(session.get(TestCaseVersion, compare_to), project_id)
    after = prd.scoped(session.get(TestCaseVersion, version_id), project_id)
    if before.case_id != after.case_id:
        raise ValidationFailed("comparison requires versions of the same test case")
    changes = []
    for key in ("title", "scenario", "steps", "expected"):
        previous, current = getattr(before, key), getattr(after, key)
        if canonical(previous) != canonical(current):
            changes.append(
                {"path": f"/{key}", "op": "replace", "before": previous, "after": current}
            )
    for key in sorted(before.data.keys() | after.data.keys()):
        path = "/data/" + key.replace("~", "~0").replace("/", "~1")
        if key not in before.data:
            changes.append(
                {"path": path, "op": "add", "after": redact({key: after.data[key]})[key]}
            )
        elif key not in after.data:
            changes.append(
                {"path": path, "op": "remove", "before": redact({key: before.data[key]})[key]}
            )
        elif canonical(before.data[key]) != canonical(after.data[key]):
            changes.append(
                {
                    "path": path,
                    "op": "replace",
                    "before": redact({key: before.data[key]})[key],
                    "after": redact({key: after.data[key]})[key],
                }
            )
    return {
        "case_id": before.case_id,
        "from": {"id": before.id, "revision": before.revision},
        "to": {"id": after.id, "revision": after.revision},
        "changes": changes,
    }


def _requirements(session, project_id, document_id):
    doc = ProjectDocument
    req = DocumentRequirement
    query = select(req, doc.id, doc.source, doc.revision).join(doc, req.document_id == doc.id)
    query = query.where(req.project_id == project_id, doc.project_id == project_id)
    if document_id is not None:
        prd.scoped(session.get(doc, document_id), project_id)
        query = query.where(doc.id == document_id)
    else:
        latest = (
            select(doc.source, func.max(doc.revision).label("revision"))
            .where(doc.project_id == project_id)
            .group_by(doc.source)
            .subquery()
        )
        query = query.join(
            latest, (doc.source == latest.c.source) & (doc.revision == latest.c.revision)
        )
    return list(session.execute(query.order_by(doc.source, req.created_at, req.id)))


def _latest_cases(session, project_id, requirement_ids):
    case = TestCaseVersion
    latest = (
        select(case.case_id, func.max(case.revision).label("revision"))
        .where(case.project_id == project_id, case.requirement_id.in_(requirement_ids))
        .group_by(case.case_id)
        .subquery()
    )
    query = (
        select(case)
        .join(latest, (case.case_id == latest.c.case_id) & (case.revision == latest.c.revision))
        .where(case.project_id == project_id)
        .order_by(case.case_id)
    )
    return list(session.scalars(query))


def _ready_scripts(session, project_id, case_ids):
    query = (
        select(WebArtifact)
        .where(
            WebArtifact.project_id == project_id,
            WebArtifact.case_version_id.in_(case_ids),
            WebArtifact.kind == "TEST",
        )
        .order_by(WebArtifact.created_at.desc(), WebArtifact.id.desc())
    )
    seen, scripts = set(), defaultdict(list)
    for asset in session.scalars(query):
        key = (asset.case_version_id, asset.environment_id)
        if key in seen:
            continue
        seen.add(key)
        try:
            web_assets.validate_task(session, project_id, asset.id, asset.digest)
        except DomainError:
            continue
        scripts[asset.case_version_id].append(asset.id)
    return scripts


def _latest_runs(session, project_id, case_ids):
    run = ExecutionRun
    query = (
        select(WebArtifact.case_version_id, run.id, run.status, run.finished_at)
        .join(AgentTask, AgentTask.web_artifact_id == WebArtifact.id)
        .join(run, run.task_id == AgentTask.id)
        .where(
            WebArtifact.project_id == project_id,
            AgentTask.project_id == project_id,
            run.project_id == project_id,
            WebArtifact.case_version_id.in_(case_ids),
            run.status.in_(TERMINAL),
            run.finished_at.is_not(None),
        )
        .order_by(run.finished_at.desc(), run.id.desc())
    )
    latest = {}
    for case_id, run_id, status, finished_at in session.execute(query):
        latest.setdefault(
            case_id, {"id": run_id, "status": status, "finished_at": finished_at.isoformat()}
        )
    return latest


def coverage(session, project_id, document_id=None, *, exclude_documents=()):
    services.get_project(session, project_id)
    source = [row for row in _requirements(session, project_id, document_id)
              if row[1] not in exclude_documents]
    cases = _latest_cases(session, project_id, [req.id for req, *_ in source])
    approved_ids = [case.id for case in cases if case.review_status == "APPROVED"]
    scripts = _ready_scripts(session, project_id, approved_ids)
    latest = _latest_runs(session, project_id, approved_ids)
    grouped = defaultdict(list)
    for case in cases:
        grouped[case.requirement_id].append(
            {
                "id": case.id,
                "case_id": case.case_id,
                "revision": case.revision,
                "review_status": case.review_status,
                "source_location": case.source_location,
                "approved_script_ids": scripts[case.id],
                "latest_run": latest.get(case.id),
            }
        )
    rows = []
    for req, doc_id, name, revision in source:
        linked = grouped[req.id]
        rows.append(
            {
                "requirement_id": req.id,
                "document_id": doc_id,
                "document_source": name,
                "document_revision": revision,
                "source_location": req.source_location,
                "review_status": req.review_status,
                "cases": linked,
                "covered": any(case["review_status"] == "APPROVED" for case in linked),
                "script_ready": any(case["approved_script_ids"] for case in linked),
                "execution_passed": any(
                    (case["latest_run"] or {}).get("status") == SUCCEEDED for case in linked
                ),
            }
        )
    reviewed = [row for row in rows if row["review_status"] == "REVIEWED"]
    covered = sum(row["covered"] for row in reviewed)
    return {
        "project_id": project_id,
        "document_id": document_id,
        "as_of": utcnow().isoformat(),
        "summary": {
            "requirements": len(rows),
            "reviewed": len(reviewed),
            "covered": covered,
            "script_ready": sum(row["script_ready"] for row in reviewed),
            "execution_passed": sum(row["execution_passed"] for row in reviewed),
            "coverage_ratio": covered / len(reviewed) if reviewed else None,
        },
        "requirements": rows,
    }
