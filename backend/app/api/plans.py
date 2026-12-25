"""Suite and plan catalog, human launch and unified result queries."""

from typing import Annotated

from fastapi import APIRouter, Header, Response

from app import plan_runs, test_plans
from app.api.v1 import Db, PageNo, PageSize
from app.core.logging import request_id_var
from app.models import TestPlan, TestSuite
from app.security.access import actor
from app.workers.tasks import enqueue_plan

router = APIRouter()


@router.post("/test-suites", status_code=201)
def create_suite(session: Db, body: test_plans.SuiteCreate):
    return test_plans.create_suite(session, body, actor=actor(), request_id=request_id_var.get())


@router.get("/test-suites")
def list_suites(session: Db, project_id: str, page: PageNo = 1, page_size: PageSize = 20):
    return test_plans.list_assets(session, TestSuite, project_id, page, page_size)


@router.get("/test-suites/{suite_id}")
def get_suite(session: Db, project_id: str, suite_id: str):
    return test_plans.asset_out(test_plans.scoped(session.get(TestSuite, suite_id), project_id))


@router.post("/test-plans", status_code=201)
def create_plan(session: Db, body: test_plans.PlanCreate):
    return test_plans.create_plan(session, body, actor=actor(), request_id=request_id_var.get())


@router.get("/test-plans")
def list_plans(session: Db, project_id: str, page: PageNo = 1, page_size: PageSize = 20):
    return test_plans.list_assets(session, TestPlan, project_id, page, page_size)


@router.get("/test-plans/{plan_id}")
def get_plan(session: Db, project_id: str, plan_id: str):
    return test_plans.asset_out(test_plans.scoped(session.get(TestPlan, plan_id), project_id))


@router.post("/plan-runs", status_code=202)
def start_plan(
    session: Db,
    body: plan_runs.RunCreate,
    response: Response,
    key: Annotated[str, Header(alias="Idempotency-Key")],
):
    run_id, created = enqueue_plan(
        session, body, key, actor=actor(), request_id=request_id_var.get()
    )
    if not created:
        response.status_code = 200
    return plan_runs.report(session, body.project_id, run_id)


@router.get("/plan-runs/{run_id}")
def get_report(session: Db, project_id: str, run_id: str):
    return plan_runs.report(session, project_id, run_id)


@router.post("/plan-runs/{run_id}/cancel")
def cancel_plan(session: Db, project_id: str, run_id: str):
    plan_runs.cancel(session, project_id, run_id, actor=actor(), request_id=request_id_var.get())
    return plan_runs.report(session, project_id, run_id)
