from typing import Annotated

from fastapi import APIRouter, Query

from app import model_costs
from app.api.v1 import Db
from app.core.logging import request_id_var
from app.security.access import actor

router = APIRouter(prefix="/model-calls")


@router.get("")
def calls(session: Db, project_id: str, page: Annotated[int, Query(ge=1)] = 1):
    return model_costs.list_calls(session, project_id, page)


@router.post("", status_code=201)
def record(session: Db, project_id: str, body: model_costs.Usage):
    return model_costs.record(
        session, project_id, body, actor=actor(), request_id=request_id_var.get()
    )


@router.post("/{call_id}/bill")
def reconcile(session: Db, project_id: str, call_id: str, body: model_costs.Bill):
    return model_costs.reconcile(
        session, project_id, call_id, body, actor=actor(), request_id=request_id_var.get()
    )
