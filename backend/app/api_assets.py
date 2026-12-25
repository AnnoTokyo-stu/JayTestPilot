"""Project-scoped OpenAPI assets and audited dependency review."""

import hashlib
import json
from collections import defaultdict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import openapi_import
from app.core.errors import Conflict, NotFound, ProjectScopeMismatch, ValidationFailed
from app.core.ids import new_id
from app.db import utcnow
from app.models import ApiDependency, ApiOperation, ApiSpec
from app.schemas import ApiDependencyCreate, ApiDependencyGraph, ApiDependencyReview, ApiSpecImport
from app.services import audit, get_project, lock_project


def _check_scope(asset, project_id: str):
    if asset is None:
        raise NotFound("API asset not found")
    if asset.project_id != project_id:
        raise ProjectScopeMismatch("API asset does not belong to project", project_id=project_id)
    return asset


def get_spec(session: Session, project_id: str, spec_id: str) -> ApiSpec:
    return _check_scope(session.get(ApiSpec, spec_id), project_id)


def list_specs(session: Session, project_id: str, page: int, page_size: int):
    get_project(session, project_id)
    scope = ApiSpec.project_id == project_id
    total = session.scalar(select(func.count()).select_from(ApiSpec).where(scope))
    rows = session.scalars(
        select(ApiSpec)
        .where(scope)
        .order_by(ApiSpec.source, ApiSpec.revision.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return rows, total


def list_operations(session: Session, project_id: str, spec_id: str) -> list[ApiOperation]:
    get_spec(session, project_id, spec_id)
    return list(
        session.scalars(
            select(ApiOperation)
            .where(ApiOperation.api_spec_id == spec_id)
            .order_by(ApiOperation.operation_id)
        )
    )


def import_spec(session: Session, data: ApiSpecImport, *, actor: str, request_id: str | None):
    get_project(session, data.project_id)
    document, canonical, version = openapi_import.parse(data.content, data.format)
    rows = openapi_import.operations(document)
    links = list(openapi_import.linked_operations(document, rows))
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    lock_project(session, data.project_id)
    source = (ApiSpec.project_id == data.project_id, ApiSpec.source == data.source)
    existing = session.scalar(select(ApiSpec).where(*source, ApiSpec.digest == digest))
    if existing is not None:
        return existing, False
    revision = (session.scalar(select(func.max(ApiSpec.revision)).where(*source)) or 0) + 1
    spec = ApiSpec(
        id=new_id("spec"),
        project_id=data.project_id,
        source=data.source,
        title=document["info"]["title"],
        openapi_version=version,
        document_version=document["info"]["version"],
        revision=revision,
        digest=digest,
        document=document,
    )
    session.add(spec)
    session.flush()
    endpoints = {
        row["operation_id"]: ApiOperation(
            id=new_id("apiop"), project_id=data.project_id, api_spec_id=spec.id, **row
        )
        for row in rows
    }
    session.add_all(endpoints.values())
    session.flush()
    for upstream, downstream, source_ref, mapping in links:
        edge = _candidate(
            data.project_id,
            {
                "source_endpoint_id": endpoints[upstream].id,
                "target_endpoint_id": endpoints[downstream].id,
                "dependency_type": "RESPONSE_FIELD",
                "mapping": mapping,
                "source": "OPENAPI",
                "source_ref": source_ref,
            },
        )
        session.add(edge)
    audit(
        session,
        actor=actor,
        action="api_spec.import",
        resource_type="api_spec",
        resource_ref=spec.id,
        project_id=data.project_id,
        request_id=request_id,
        digest=digest,
        revision=revision,
        operation_count=len(rows),
        candidate_count=len(links),
    )
    session.commit()
    return spec, True


def _candidate(project_id: str, fields: dict) -> ApiDependency:
    canonical = json.dumps(fields, sort_keys=True, separators=(",", ":"))
    return ApiDependency(
        id=new_id("apidep"),
        project_id=project_id,
        status="PROPOSED",
        digest=hashlib.sha256(canonical.encode()).hexdigest(),
        **fields,
    )


def propose_dependency(
    session: Session, data: ApiDependencyCreate, *, actor: str, request_id: str | None
):
    lock_project(session, data.project_id)
    for endpoint_id in (data.source_endpoint_id, data.target_endpoint_id):
        _check_scope(session.get(ApiOperation, endpoint_id), data.project_id)
    if data.source_endpoint_id == data.target_endpoint_id:
        raise ValidationFailed("dependency must connect distinct operation versions")
    candidate = _candidate(data.project_id, data.model_dump(exclude={"project_id"}))
    existing = session.scalar(
        select(ApiDependency).where(
            ApiDependency.project_id == data.project_id, ApiDependency.digest == candidate.digest
        )
    )
    if existing is not None:
        return existing, False
    session.add(candidate)
    audit(
        session,
        actor=actor,
        action="api_dependency.propose",
        resource_type="api_dependency",
        resource_ref=candidate.id,
        project_id=data.project_id,
        request_id=request_id,
        source=candidate.source,
    )
    session.commit()
    return candidate, True


def _ensure_acyclic(session: Session, edge: ApiDependency) -> None:
    outgoing = defaultdict(list)
    for source, target in session.execute(
        select(ApiDependency.source_endpoint_id, ApiDependency.target_endpoint_id).where(
            ApiDependency.project_id == edge.project_id, ApiDependency.status == "CONFIRMED"
        )
    ):
        outgoing[source].append(target)
    pending = [edge.target_endpoint_id]
    visited = set()
    while pending:
        node = pending.pop()
        if node == edge.source_endpoint_id:
            raise Conflict("confirming this dependency would create a cycle")
        if node not in visited:
            visited.add(node)
            pending.extend(outgoing[node])


def review_dependency(
    session: Session,
    project_id: str,
    dependency_id: str,
    data: ApiDependencyReview,
    *,
    actor: str,
    request_id: str | None,
) -> ApiDependency:
    lock_project(session, project_id)
    edge = _check_scope(session.get(ApiDependency, dependency_id), project_id)
    if edge.status != "PROPOSED":
        if edge.status == data.decision and edge.review_note == data.note:
            return edge
        raise Conflict("dependency already reviewed")
    if data.decision == "CONFIRMED":
        _ensure_acyclic(session, edge)
    edge.status = data.decision
    edge.reviewed_by = actor
    edge.review_note = data.note
    edge.reviewed_at = utcnow()
    audit(
        session,
        actor=actor,
        action="api_dependency.review",
        resource_type="api_dependency",
        resource_ref=edge.id,
        project_id=project_id,
        request_id=request_id,
        decision=edge.status,
    )
    session.commit()
    return edge


def get_dependency_graph(session: Session, project_id: str) -> ApiDependencyGraph:
    get_project(session, project_id)
    nodes = session.scalars(
        select(ApiOperation)
        .where(ApiOperation.project_id == project_id)
        .order_by(ApiOperation.api_spec_id, ApiOperation.operation_id)
    ).all()
    edges = session.scalars(
        select(ApiDependency)
        .where(ApiDependency.project_id == project_id)
        .order_by(ApiDependency.created_at, ApiDependency.id)
    ).all()
    return ApiDependencyGraph(nodes=nodes, edges=edges)
