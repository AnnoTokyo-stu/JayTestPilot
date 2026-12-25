"""Local PRD intake, human review, and signed Web execution endpoints."""

from typing import Annotated

from fastapi import APIRouter, Header, Response

from app import execution, prd, web_assets, web_locator
from app.api.v1 import Db, _task_out
from app.core.errors import Conflict, NotFound
from app.core.logging import request_id_var
from app.flow_compile import sha256
from app.flow_contract import ReviewCreate
from app.models import ExecutionAttachment, ProjectDocument, TestCaseVersion
from app.schemas import TaskOut
from app.security.access import actor
from app.trace_preview import preview
from app.workers.tasks import dispatch

router = APIRouter()


def _audit_context():
    return {"actor": actor(), "request_id": request_id_var.get()}


@router.post("/documents", status_code=201)
def import_document(session: Db, body: prd.DocumentImport, response: Response):
    doc, created = prd.import_document(session, body, **_audit_context())
    if not created:
        response.status_code = 200
    return prd.document_out(session, doc)


@router.get("/documents/{document_id}")
def document(session: Db, project_id: str, document_id: str):
    return prd.document_out(
        session, prd.scoped(session.get(ProjectDocument, document_id), project_id)
    )


@router.get("/documents/{document_id}/original")
def original_document(session: Db, project_id: str, document_id: str):
    doc = prd.scoped(session.get(ProjectDocument, document_id), project_id)
    return Response(
        doc.original,
        media_type="application/octet-stream",
        headers={
            "X-Content-SHA256": doc.sha256,
            "Content-Disposition": f'attachment; filename="prd.{doc.format}"',
        },
    )


@router.get("/test-case-versions/{case_id}")
def test_case(session: Db, project_id: str, case_id: str):
    return prd.case_out(prd.scoped(session.get(TestCaseVersion, case_id), project_id))


@router.patch("/test-case-versions/{case_id}", status_code=201)
def edit_case(session: Db, project_id: str, case_id: str, body: prd.CaseEdit):
    return prd.case_out(prd.edit_case(session, project_id, case_id, body, **_audit_context()))


@router.post("/test-case-versions/{case_id}/review")
def review_case(session: Db, project_id: str, case_id: str, body: prd.CaseReview):
    return prd.case_out(prd.review_case(session, project_id, case_id, body, **_audit_context()))


@router.post("/case-batches/review")
def batch_review(session: Db, project_id: str, body: prd.BatchReview):
    return prd.review_batch(session, project_id, body, **_audit_context())


@router.get("/test-case-versions/{case_id}/collection-draft")
def collection_draft(session: Db, project_id: str, case_id: str):
    return prd.collection_draft(session, project_id, case_id)


@router.post("/page-snapshots", status_code=202)
def create_snapshot(session: Db, body: web_assets.SnapshotCreate):
    asset, task = web_assets.create_snapshot(session, body, **_audit_context())
    dispatch(task)
    return web_assets.asset_out(session, asset)


@router.get("/page-snapshots/{snapshot_id}")
def page_snapshot(session: Db, project_id: str, snapshot_id: str):
    asset = web_assets.get_asset(session, project_id, snapshot_id, "SNAPSHOT")
    return web_assets.asset_out(session, asset)


@router.post("/web-scripts", status_code=201)
def create_script(session: Db, body: web_assets.ScriptCreate):
    return web_assets.asset_out(
        session, web_assets.create_script(session, body, **_audit_context())
    )


@router.get("/web-scripts/{script_id}")
def web_script(session: Db, project_id: str, script_id: str):
    return web_assets.asset_out(
        session, web_assets.get_asset(session, project_id, script_id, "TEST")
    )


@router.get("/web-scripts/{script_id}/script")
def download_script(session: Db, project_id: str, script_id: str):
    asset = web_assets.get_asset(session, project_id, script_id, "TEST")
    if sha256(asset.script) != asset.script_sha256:
        raise Conflict("Web script checksum mismatch")
    return Response(
        asset.script, media_type="text/plain", headers={"X-Content-SHA256": asset.script_sha256}
    )


@router.post("/web-scripts/{script_id}/locator-checks", status_code=202)
def locator_check(session: Db, project_id: str, script_id: str, body: web_locator.CheckCreate):
    asset, task = web_locator.create_check(session, project_id, script_id, body, **_audit_context())
    dispatch(task)
    return web_assets.asset_out(session, asset)


@router.post("/web-scripts/{script_id}/locator-repairs", status_code=201)
def locator_repair(session: Db, project_id: str, script_id: str, body: web_locator.RepairCreate):
    return web_assets.asset_out(
        session, web_locator.create_repair(session, project_id, script_id, body, **_audit_context())
    )


@router.post("/web-scripts/{script_id}/review")
def review_script(session: Db, project_id: str, script_id: str, body: ReviewCreate):
    return web_assets.asset_out(
        session, web_assets.review_script(session, project_id, script_id, body, **_audit_context())
    )


@router.post("/web-scripts/{script_id}/runs", status_code=202, response_model=TaskOut)
def run_script(
    session: Db,
    project_id: str,
    script_id: str,
    body: web_assets.WebRunCreate,
    response: Response,
    key: Annotated[str, Header(alias="Idempotency-Key")],
):
    task, created = web_assets.submit_run(
        session, project_id, script_id, body, key, **_audit_context()
    )
    if created:
        dispatch(task)
    else:
        response.status_code = 200
    return _task_out(session, task)


def _scoped_attachment(session: Db, project_id: str, run_id: str, attachment_id: str):
    execution._scoped_run(session, project_id, run_id)
    attachment = session.get(ExecutionAttachment, attachment_id)
    if attachment is None or attachment.run_id != run_id:
        raise NotFound("run attachment not found")
    return attachment


@router.get("/test-runs/{run_id}/attachments/{attachment_id}/timeline")
def trace_timeline(session: Db, project_id: str, run_id: str, attachment_id: str):
    attachment = _scoped_attachment(session, project_id, run_id, attachment_id)
    if attachment.kind != "PLAYWRIGHT_TRACE":
        raise NotFound("attachment is not a controlled trace")
    return {"sha256": attachment.sha256, **preview(attachment.data)}


@router.get("/test-runs/{run_id}/attachments/{attachment_id}")
def download_attachment(session: Db, project_id: str, run_id: str, attachment_id: str):
    attachment = _scoped_attachment(session, project_id, run_id, attachment_id)
    mime, filename = {
        "SCREENSHOT": ("image/png", "failure.png"),
        "PLAYWRIGHT_TRACE": ("application/zip", "trace.zip"),
    }[attachment.kind]
    return Response(
        attachment.data,
        media_type=mime,
        headers={
            "X-Content-SHA256": attachment.sha256,
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )
