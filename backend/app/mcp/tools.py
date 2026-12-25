"""MCP 适配层。读取平台数据、导入合成契约并生成待审核依赖候选。

工具返回与 REST 同一数据源、同一 ID、同一状态值，且不含 Secret 明文。
"""

from typing import Any

from pydantic import Field
from sqlalchemy import select

from app import (
    api_assets,
    execution,
    flow_services,
    knowledge,
    plan_runs,
    prd,
    shared_fixtures,
    skills,
    test_plans,
    traceability,
    web_assets,
)
from app.core.errors import TargetNotAuthorized, ValidationFailed
from app.db import get_sessionmaker
from app.flow_contract import FlowCreate, FlowOut, PreflightCreate
from app.models import (
    DEFAULT_ORGANIZATION_ID,
    DocumentRequirement,
    ProjectDocument,
    TestCaseVersion,
)
from app.schemas import ApiDependencyCreate, ApiDependencyOut, ApiSpecImport, ApiSpecOut
from app.security.access import (
    LOCAL,
    MCP_LOCAL,
    EnterpriseIdentity,
    current_identity,
    require_default_project,
)
from app.security.secrets import redact
from app.services import get_approval, get_project, list_environments, list_projects
from app.services import get_task as _get_task
from app.workers.tasks import enqueue_plan

READ_ONLY_TOOLS = (
    "list_projects",
    "get_project_context",
    "list_project_environments",
    "get_task_status",
    "get_api_dependency_graph",
    "get_preflight_status",
    "get_test_result",
    "get_prd_trace",
    "get_page_snapshot",
    "get_plan_run",
    "list_shared_fixtures",
    "get_case_version_diff",
    "get_requirement_coverage",
    "get_project_knowledge",
    "get_project_skill",
)


def _session():
    return get_sessionmaker()()


def _actor() -> str:
    identity = current_identity.get()
    return MCP_LOCAL.actor if identity is LOCAL else identity.actor


def tool_list_projects() -> dict[str, Any]:
    session = _session()
    try:
        identity = current_identity.get()
        rows, total = list_projects(
            session, 1, 200, project_ids=identity.project_scope,
            organization_id=None if isinstance(identity, EnterpriseIdentity) else DEFAULT_ORGANIZATION_ID,
        )
        return {
            "total": total,
            "projects": [
                {
                    "project_id": p.id,
                    "organization_id": p.organization_id,
                    "name": p.name,
                    "status": p.status,
                    "default_environment_id": p.default_environment_id,
                }
                for p in rows
            ],
        }
    finally:
        session.close()


def tool_get_project_context(project_id: str) -> dict[str, Any]:
    session = _session()
    try:
        project = get_project(session, project_id)
        environments, _ = list_environments(session, project_id, 1, 200)
        return {
            "project_id": project.id,
            "name": project.name,
            "status": project.status,
            "default_environment_id": project.default_environment_id,
            "environments": [
                {
                    "environment_id": e.id,
                    "name": e.name,
                    "base_url": e.base_url,
                    "allowed_hosts": e.allowed_hosts,
                    "allow_dynamic_actions": e.allow_dynamic_actions,
                    "enabled": e.enabled,
                    "version": e.version,
                    # 只投影引用名，不投影引用值，也没有明文。
                    "secret_names": sorted(e.secret_refs),
                    "variables": redact(e.variables),
                }
                for e in environments
            ],
        }
    finally:
        session.close()


def tool_list_project_environments(project_id: str) -> dict[str, Any]:
    return {"environments": tool_get_project_context(project_id)["environments"]}


def tool_get_task_status(task_id: str, project_id: str | None = None) -> dict[str, Any]:
    session = _session()
    try:
        task = _get_task(session, task_id, project_id=project_id)
        if project_id is None:
            require_default_project(task.project_id)
        approval = get_approval(session, task.id)
        return {
            "task_id": task.id,
            "project_id": task.project_id,
            "environment_id": task.environment_id,
            "task_type": task.task_type,
            "status": task.status,
            "requires_approval": task.requires_approval,
            "attempt_count": task.attempt_count,
            "reason_code": task.reason_code,
            "run_ids": execution.run_ids(session, task.id)
            if task.preflight_id or task.web_artifact_id or task.task_type == "postman_plan_run"
            else [],
            "approval": None
            if approval is None
            else {
                "approver": approval.approver,
                "approved_execution_version": approval.approved_execution_version,
                "approved_at": approval.approved_at.isoformat(),
            },
            "created_at": task.created_at.isoformat(),
            "updated_at": task.updated_at.isoformat(),
        }
    finally:
        session.close()


def tool_import_openapi(**arguments) -> dict:
    data = ApiSpecImport.model_validate(arguments)
    with _session() as session:
        spec, created = api_assets.import_spec(session, data, actor=_actor(), request_id=None)
        return {"spec": ApiSpecOut.model_validate(spec).model_dump(mode="json"), "created": created}


def tool_get_api_dependency_graph(project_id: str) -> dict:
    with _session() as session:
        graph = api_assets.get_dependency_graph(session, project_id)
        protected = knowledge.enrolled_assets(session, project_id, "OPENAPI")
        nodes = [node for node in graph.nodes if node.api_spec_id not in protected]
        ids = {node.id for node in nodes}
        edges = [edge for edge in graph.edges if
                 edge.source_endpoint_id in ids and edge.target_endpoint_id in ids]
        return graph.model_copy(update={"nodes": nodes, "edges": edges}).model_dump(mode="json")


def tool_propose_api_dependency(**arguments) -> dict:
    data = ApiDependencyCreate.model_validate({**arguments, "source": "AI_SUGGESTED"})
    with _session() as session:
        edge, created = api_assets.propose_dependency(session, data, actor=_actor(), request_id=None)
        return {"dependency": ApiDependencyOut.model_validate(edge).model_dump(mode="json"), "created": created}


def tool_create_api_business_flow(**arguments) -> dict:
    data = FlowCreate.model_validate(arguments)
    with _session() as session:
        flow = flow_services.create_flow(session, data, actor=_actor(), request_id=None)
        return FlowOut.model_validate(flow).model_dump(mode="json", exclude={"fixtures", "steps"})


def tool_run_preflight(**arguments) -> dict:
    data = PreflightCreate.model_validate(arguments)
    if data.mode != "STATIC":
        raise ValidationFailed("MCP only supports static preflight")
    with _session() as session:
        run = flow_services.run_preflight(session, data, actor=_actor(), request_id=None)
        return run.model_dump(mode="json", exclude={"ir", "decision"})


def tool_get_preflight_status(project_id: str, preflight_id: str) -> dict:
    with _session() as session:
        run = flow_services.get_preflight(session, project_id, preflight_id)
        return run.model_dump(mode="json", exclude={"ir", "decision"})


def tool_get_test_result(project_id: str, run_id: str) -> dict:
    with _session() as session:
        return execution.get_result(session, project_id, run_id)


def tool_get_prd_trace(project_id: str, document_id: str) -> dict:
    with _session() as session:
        doc = prd.scoped(session.get(ProjectDocument, document_id), project_id)
        if doc.id in knowledge.enrolled_assets(session, project_id, "DOCUMENT"):
            raise TargetNotAuthorized("知识库资料通过 get_project_knowledge 提供获准摘录")
        result = prd.document_out(session, doc)
        del result["segments"]
        return result


def tool_get_page_snapshot(project_id: str, snapshot_id: str) -> dict:
    with _session() as session:
        asset = web_assets.get_asset(session, project_id, snapshot_id, "SNAPSHOT")
        return web_assets.asset_out(session, asset)


def tool_create_test_suite(**arguments) -> dict:
    body = test_plans.SuiteCreate.model_validate(arguments)
    with _session() as session:
        return test_plans.create_suite(session, body, actor=_actor(), request_id=None)


def tool_create_test_plan(**arguments) -> dict:
    body = test_plans.PlanCreate.model_validate(arguments)
    with _session() as session:
        return test_plans.create_plan(session, body, actor=_actor(), request_id=None)


class PlanRunStart(plan_runs.RunCreate):
    idempotency_key: str = Field(min_length=1, max_length=200)


def tool_start_plan_run(**arguments) -> dict:
    request = PlanRunStart.model_validate(arguments)
    body = plan_runs.RunCreate.model_validate(request.model_dump(exclude={"idempotency_key"}))
    with _session() as session:
        run_id, created = enqueue_plan(
            session, body, request.idempotency_key, actor=_actor(), request_id=None
        )
        return {"task_id": run_id, "project_id": body.project_id, "created": created}


def tool_get_plan_run(project_id: str, run_id: str) -> dict:
    with _session() as session:
        return plan_runs.report(session, project_id, run_id)


def tool_list_shared_fixtures(project_id: str) -> dict:
    with _session() as session:
        return shared_fixtures.list_fixtures(session, project_id)


def tool_get_case_version_diff(project_id: str, version_id: str, compare_to: str) -> dict:
    with _session() as session:
        protected = knowledge.enrolled_assets(session, project_id, "DOCUMENT")
        source = session.scalar(
            select(DocumentRequirement.document_id)
            .join(TestCaseVersion, TestCaseVersion.requirement_id == DocumentRequirement.id)
            .where(TestCaseVersion.id == version_id, TestCaseVersion.project_id == project_id)
        )
        if source in protected:
            raise TargetNotAuthorized("知识库资料通过 get_project_knowledge 提供获准摘录")
        return traceability.case_diff(session, project_id, version_id, compare_to)


def tool_get_requirement_coverage(project_id: str, document_id: str | None = None) -> dict:
    with _session() as session:
        protected = knowledge.enrolled_assets(session, project_id, "DOCUMENT")
        if document_id in protected:
            raise TargetNotAuthorized("知识库资料通过 get_project_knowledge 提供获准摘录")
        return traceability.coverage(session, project_id, document_id, exclude_documents=protected)


def tool_get_project_knowledge(**arguments) -> dict:
    request = knowledge.SearchRequest.model_validate(arguments)
    with _session() as session:
        return knowledge.search(session, request, cloud=True)


def tool_get_project_skill(**arguments) -> dict:
    request = skills.Lookup.model_validate(arguments)
    with _session() as session:
        return skills.lookup_public(session, request)


TOOLS = {
    "list_projects": tool_list_projects,
    "get_project_context": tool_get_project_context,
    "list_project_environments": tool_list_project_environments,
    "get_task_status": tool_get_task_status,
    "get_api_dependency_graph": tool_get_api_dependency_graph,
    "import_openapi": tool_import_openapi,
    "propose_api_dependency": tool_propose_api_dependency,
    "create_api_business_flow": tool_create_api_business_flow,
    "run_preflight": tool_run_preflight,
    "get_preflight_status": tool_get_preflight_status,
    "get_test_result": tool_get_test_result,
    "get_prd_trace": tool_get_prd_trace,
    "get_page_snapshot": tool_get_page_snapshot,
    "create_test_suite": tool_create_test_suite,
    "create_test_plan": tool_create_test_plan,
    "start_plan_run": tool_start_plan_run,
    "get_plan_run": tool_get_plan_run,
    "list_shared_fixtures": tool_list_shared_fixtures,
    "get_case_version_diff": tool_get_case_version_diff,
    "get_requirement_coverage": tool_get_requirement_coverage,
    "get_project_knowledge": tool_get_project_knowledge,
    "get_project_skill": tool_get_project_skill,
}
