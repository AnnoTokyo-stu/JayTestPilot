"""Fixture catalog, human review and case traceability queries."""

from fastapi import APIRouter

from app import prd, shared_fixtures, traceability
from app.api.v1 import Db, PageNo, PageSize
from app.core.logging import request_id_var
from app.flow_contract import ReviewCreate
from app.security.access import actor

router = APIRouter()


@router.post("/shared-fixtures", status_code=201)
def create_fixture(session: Db, body: shared_fixtures.FixtureCreate):
    return shared_fixtures.create(session, body, actor=actor(), request_id=request_id_var.get())


@router.get("/shared-fixtures")
def list_fixtures(session: Db, project_id: str, page: PageNo = 1, page_size: PageSize = 20):
    return shared_fixtures.list_fixtures(session, project_id, page, page_size)


@router.get("/shared-fixtures/{version_id}")
def get_fixture(session: Db, project_id: str, version_id: str):
    fixture = shared_fixtures.get(session, project_id, version_id)
    return shared_fixtures.fixture_out(fixture, include_values=True)


@router.post("/shared-fixtures/{version_id}/review")
def review_fixture(session: Db, project_id: str, version_id: str, body: ReviewCreate):
    return shared_fixtures.review(
        session, project_id, version_id, body, actor=actor(), request_id=request_id_var.get()
    )


@router.post("/requirements/{requirement_id}/review")
def review_requirement(
    session: Db, project_id: str, requirement_id: str, body: prd.RequirementReview
):
    return prd.review_requirement(
        session, project_id, requirement_id, body, actor=actor(), request_id=request_id_var.get()
    )


@router.get("/test-case-versions/{version_id}/diff")
def case_diff(session: Db, project_id: str, version_id: str, compare_to: str):
    return traceability.case_diff(session, project_id, version_id, compare_to)


@router.get("/requirement-coverage")
def coverage(session: Db, project_id: str, document_id: str | None = None):
    return traceability.coverage(session, project_id, document_id)
