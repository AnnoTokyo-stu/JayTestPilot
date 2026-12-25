"""Local operator endpoints for Skills management."""

from typing import Annotated

from fastapi import APIRouter, Query

from app import skills
from app.api.v1 import Db
from app.core.logging import request_id_var
from app.security.access import actor

router = APIRouter(prefix="/skills")
Page = Annotated[int, Query(ge=1)]


def _audit_context():
    return {"actor": actor(), "request_id": request_id_var.get()}


@router.get("/templates")
def templates():
    return {"items": skills.templates()}


@router.get("/versions")
def list_versions(session: Db, project_id: str, page: Page = 1):
    return skills.list_versions(session, project_id, page)


@router.post("/versions", status_code=201)
def create(session: Db, body: skills.Create):
    return skills.create(session, body, **_audit_context())


@router.get("/versions/{version_id}")
def detail(session: Db, project_id: str, version_id: str, page: Page = 1):
    return skills.detail(session, project_id, version_id, page)


@router.post("/versions/{version_id}/validate")
def validate(session: Db, project_id: str, version_id: str):
    return skills.validate(session, project_id, version_id, **_audit_context())


@router.post("/versions/{version_id}/review")
def review(session: Db, project_id: str, version_id: str, body: skills.Review):
    return skills.review(session, project_id, version_id, body, **_audit_context())


@router.post("/versions/{version_id}/uses")
def record_use(session: Db, project_id: str, version_id: str, body: skills.Use):
    return skills.apply(session, project_id, version_id, body, **_audit_context())
