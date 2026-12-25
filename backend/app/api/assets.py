"""REST projection for the P1-03 API catalog."""

from fastapi import APIRouter, Response

from app import api_assets
from app.api.v1 import Db, PageNo, PageSize
from app.core.logging import request_id_var
from app.schemas import (
    ApiDependencyCreate,
    ApiDependencyGraph,
    ApiDependencyOut,
    ApiDependencyReview,
    ApiOperationOut,
    ApiSpecDetail,
    ApiSpecImport,
    ApiSpecOut,
    Page,
)
from app.security.access import actor

router = APIRouter()


@router.post("/api-specs", response_model=ApiSpecOut, status_code=201)
def import_spec(session: Db, body: ApiSpecImport, response: Response):
    spec, created = api_assets.import_spec(
        session, body, actor=actor(), request_id=request_id_var.get()
    )
    if not created:
        response.status_code = 200
    return spec


@router.get("/api-specs", response_model=Page[ApiSpecOut])
def list_specs(session: Db, project_id: str, page: PageNo = 1, page_size: PageSize = 20):
    rows, total = api_assets.list_specs(session, project_id, page, page_size)
    return Page(
        items=[ApiSpecOut.model_validate(row) for row in rows],
        page=page,
        page_size=page_size,
        total=total,
    )


@router.get("/api-specs/{spec_id}", response_model=ApiSpecDetail)
def get_spec(session: Db, project_id: str, spec_id: str):
    return api_assets.get_spec(session, project_id, spec_id)


@router.get("/api-endpoints", response_model=list[ApiOperationOut])
def list_operations(session: Db, project_id: str, api_spec_id: str):
    return api_assets.list_operations(session, project_id, api_spec_id)


@router.get("/api-dependencies/graph", response_model=ApiDependencyGraph)
def get_dependency_graph(session: Db, project_id: str):
    return api_assets.get_dependency_graph(session, project_id)


@router.post("/api-dependencies", response_model=ApiDependencyOut, status_code=201)
def propose_dependency(session: Db, body: ApiDependencyCreate, response: Response):
    edge, created = api_assets.propose_dependency(
        session, body, actor=actor(), request_id=request_id_var.get()
    )
    if not created:
        response.status_code = 200
    return edge


@router.post("/api-dependencies/{dependency_id}/review", response_model=ApiDependencyOut)
def review_dependency(session: Db, project_id: str, dependency_id: str, body: ApiDependencyReview):
    return api_assets.review_dependency(
        session, project_id, dependency_id, body, actor=actor(), request_id=request_id_var.get()
    )
