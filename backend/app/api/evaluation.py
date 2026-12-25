"""REST endpoints for local Agent Evaluation."""

from typing import Annotated

from fastapi import APIRouter, Query

from app import evaluation
from app.api.v1 import Db
from app.core.logging import request_id_var
from app.security.access import actor

router = APIRouter(prefix="/agent-evaluations")


@router.get("")
def list_rounds(session: Db, project_id: str, page: Annotated[int, Query(ge=1)] = 1):
    return evaluation.list_rounds(session, project_id, page)


@router.post("", status_code=201)
def import_round(session: Db, project_id: str, body: evaluation.Import):
    return evaluation.import_round(
        session, project_id, body, actor=actor(), request_id=request_id_var.get(),
    )


@router.get("/{evaluation_id}")
def get_round(session: Db, project_id: str, evaluation_id: str, baseline_id: str | None = None):
    return evaluation.detail(session, project_id, evaluation_id, baseline_id)


@router.get("/{evaluation_id}/samples/{sample_key}")
def get_sample(session: Db, project_id: str, evaluation_id: str, sample_key: str):
    return evaluation.sample_evidence(session, project_id, evaluation_id, sample_key)
