"""REST endpoints for API flow preparation and local human review."""

from fastapi import APIRouter, Query, Response

from app import agent_assets, flow_services
from app.api.v1 import Db
from app.core.logging import request_id_var
from app.flow_contract import FlowCreate, FlowOut, PreflightCreate, PreflightOut, ReviewCreate
from app.security.access import actor

router = APIRouter()


@router.post("/api-business-flows", response_model=FlowOut, status_code=201)
def create_flow(session: Db, body: FlowCreate):
    return flow_services.create_flow(session, body, actor=actor(), request_id=request_id_var.get())


@router.get("/api-business-flows/{flow_id}", response_model=FlowOut)
def get_flow(session: Db, project_id: str, flow_id: str):
    return flow_services.get_flow(session, project_id, flow_id)


@router.post("/preflight-runs", response_model=PreflightOut, status_code=201)
def run_preflight(session: Db, body: PreflightCreate):
    return flow_services.run_preflight(session, body, actor=actor(), request_id=request_id_var.get())


@router.get("/preflight-runs/{preflight_id}", response_model=PreflightOut)
def get_preflight(session: Db, project_id: str, preflight_id: str):
    return flow_services.get_preflight(session, project_id, preflight_id)


@router.get("/preflight-runs/{preflight_id}/script", response_class=Response)
def get_script(session: Db, project_id: str, preflight_id: str):
    script, digest = flow_services.get_script(session, project_id, preflight_id)
    return Response(script, media_type="text/x-python", headers={"X-Script-SHA256": digest})


@router.post("/preflight-runs/{preflight_id}/review", response_model=PreflightOut)
def review_preflight(session: Db, project_id: str, preflight_id: str, body: ReviewCreate):
    return flow_services.review_preflight(
        session, project_id, preflight_id, body, actor=actor(), request_id=request_id_var.get()
    )


@router.get("/agent/assets")
def search_assets(session: Db, project_id: str, q: str = Query("", max_length=120)):
    return agent_assets.search(session, project_id, q.strip())
