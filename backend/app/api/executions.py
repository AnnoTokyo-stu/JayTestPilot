"""Submit, monitor and cancel a locally approved API execution."""

from typing import Annotated

from fastapi import APIRouter, Header, Response

from app import execution
from app.api.v1 import Db, _task_out
from app.core.logging import request_id_var
from app.schemas import TaskOut
from app.security.access import actor
from app.workers.tasks import dispatch

router = APIRouter()


@router.post("/test-runs", response_model=TaskOut, status_code=202)
def start_execution(
    session: Db,
    body: execution.ExecutionCreate,
    response: Response,
    key: Annotated[str, Header(alias="Idempotency-Key")],
):
    task, created = execution.submit_execution(
        session, body, key=key, actor=actor(), request_id=request_id_var.get()
    )
    if created:
        dispatch(task)
    else:
        response.status_code = 200
    return _task_out(session, task)


@router.get("/test-runs/{run_id}")
def get_execution(session: Db, run_id: str, project_id: str):
    return execution.get_result(session, project_id, run_id)


@router.get("/test-runs/{run_id}/evidence/{evidence_id}")
def get_evidence(session: Db, run_id: str, evidence_id: str, project_id: str):
    return execution.get_evidence(session, project_id, run_id, evidence_id)


@router.post("/tasks/{task_id}/cancel", response_model=TaskOut)
def cancel_execution(session: Db, task_id: str, project_id: str):
    task = execution.cancel_task(
        session, project_id, task_id, actor=actor(), request_id=request_id_var.get()
    )
    return _task_out(session, task)


@router.post("/tasks/{task_id}/retry", response_model=TaskOut, status_code=202)
def retry_execution(session: Db, task_id: str, project_id: str):
    task = execution.retry_task(
        session, project_id, task_id, actor=actor(), request_id=request_id_var.get()
    )
    dispatch(task)
    return _task_out(session, task)
