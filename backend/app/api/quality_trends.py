"""Read-only quality trends and explicit coverage snapshot capture."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from app import quality_trends
from app.api.v1 import Db
from app.core.logging import request_id_var
from app.security.access import actor

router = APIRouter(prefix="/quality-trends")


@router.get("")
def report(session: Db, project_id: str, start: date, end: date,
           grain: quality_trends.Grain = "day", channel: quality_trends.Channel = "all"):
    return quality_trends.report(session, project_id, quality_trends.Window(start, end, grain), channel)


@router.get("/failures")
def failures(session: Db, project_id: str, start: date, end: date,
             reason: Annotated[str, Query(min_length=1, max_length=64)],
             channel: quality_trends.Channel = "all", page: Annotated[int, Query(ge=1)] = 1):
    return quality_trends.failure_details(
        session, project_id, quality_trends.Window(start, end), channel, reason, page,
    )


@router.post("/coverage-snapshots", status_code=201)
def capture(session: Db, project_id: str):
    return quality_trends.capture(session, project_id, actor=actor(), request_id=request_id_var.get())


@router.get("/coverage-snapshots/{snapshot_id}")
def snapshot(session: Db, project_id: str, snapshot_id: str):
    return quality_trends.coverage_detail(session, project_id, snapshot_id)
