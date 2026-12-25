"""Project-scoped, immutable revisions of suites and plans."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app import execution, services
from app.core.errors import NotFound, ProjectScopeMismatch, ValidationFailed
from app.core.ids import new_id
from app.models import ApiBusinessFlow, TestCaseVersion, TestPlan, TestSuite
from app.schemas import AssetText

MAX_ITEMS = 24


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SuiteItem(StrictModel):
    kind: Literal["API", "WEB", "POSTMAN"]
    version_id: AssetText
    environment_id: AssetText
    timeout_seconds: int = Field(default=75, ge=1, le=300)


class SuiteCreate(StrictModel):
    project_id: AssetText
    name: AssetText
    items: list[SuiteItem] = Field(min_length=1, max_length=MAX_ITEMS)


class PlanCreate(StrictModel):
    project_id: AssetText
    name: AssetText
    suite_ids: list[AssetText] = Field(min_length=1, max_length=MAX_ITEMS)
    failure_policy: Literal["STOP", "CONTINUE"] = "STOP"
    max_attempts: int = Field(default=execution.MAX_ATTEMPTS, ge=1, le=execution.MAX_ATTEMPTS)


def scoped(row, project_id):
    if row is None:
        raise NotFound("test management asset not found")
    if row.project_id != project_id:
        raise ProjectScopeMismatch("test management asset belongs to another project")
    return row


def item_asset(session, project_id, item):
    if item["kind"] == "POSTMAN":
        from app.plan_collections import resolve

        return resolve(session, project_id, item["version_id"], item["environment_id"])[0]
    model = ApiBusinessFlow if item["kind"] == "API" else TestCaseVersion
    return scoped(session.get(model, item["version_id"]), project_id)


def _create(session, model, body, *, actor, request_id, prefix):
    revision = session.scalar(
        select(func.max(model.revision)).where(
            model.project_id == body.project_id, model.name == body.name
        )
    )
    asset = model(id=new_id(prefix), revision=(revision or 0) + 1, **body.model_dump())
    session.add(asset)
    services.audit(
        session,
        actor=actor,
        request_id=request_id,
        action=f"{prefix}.create",
        resource_type=prefix,
        resource_ref=asset.id,
        project_id=asset.project_id,
        revision=asset.revision,
    )
    session.commit()
    return asset_out(asset)


def create_suite(session, body: SuiteCreate, *, actor, request_id):
    services.lock_project(session, body.project_id)
    for item in body.items:
        services.get_environment(session, item.environment_id, project_id=body.project_id)
        asset = item_asset(session, body.project_id, item.model_dump())
        if item.kind == "WEB" and asset.scenario == "HTTP_READ":
            raise ValidationFailed("请先将只读查询生成为集合并审批")
        if item.kind == "WEB" and asset.review_status != "APPROVED":
            raise ValidationFailed("suite requires a human-reviewed Web case version")
    return _create(session, TestSuite, body, actor=actor, request_id=request_id, prefix="suite")


def create_plan(session, body: PlanCreate, *, actor, request_id):
    services.lock_project(session, body.project_id)
    suites_for_plan(session, body.project_id, body.suite_ids)
    return _create(session, TestPlan, body, actor=actor, request_id=request_id, prefix="plan")


def suites_for_plan(session, project_id, suite_ids):
    suites = [scoped(session.get(TestSuite, suite_id), project_id) for suite_id in suite_ids]
    if sum(len(suite.items) for suite in suites) > MAX_ITEMS:
        raise ValidationFailed(f"plan can contain at most {MAX_ITEMS} execution items")
    return suites


def asset_out(asset):
    result = {
        "id": asset.id,
        "project_id": asset.project_id,
        "name": asset.name,
        "revision": asset.revision,
        "created_at": asset.created_at.isoformat(),
    }
    if isinstance(asset, TestSuite):
        result["items"] = asset.items
    else:
        result.update(
            suite_ids=asset.suite_ids,
            failure_policy=asset.failure_policy,
            max_attempts=asset.max_attempts,
        )
    return result


def list_assets(session, model, project_id, page, page_size):
    services.get_project(session, project_id)
    rows = session.scalars(
        select(model)
        .where(model.project_id == project_id)
        .order_by(model.name, model.revision.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    total = session.scalar(
        select(func.count()).select_from(model).where(model.project_id == project_id)
    )
    return {
        "items": [asset_out(row) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total,
    }
