"""Manage enterprise identities and project grants. Tokens are registered as hashes."""

import json
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from app import services
from app.api.access import enterprise_request
from app.api.v1 import Db
from app.core.config import get_settings
from app.core.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from app.core.ids import new_id
from app.core.logging import request_id_var
from app.db import utcnow
from app.models import (
    Account,
    AgentTask,
    AuditLog,
    DashboardSession,
    Organization,
    OrganizationMember,
    Project,
    ProjectMember,
    RunnerNode,
)
from app.security.access import (
    BOOTSTRAP,
    AccountKind,
    Actor,
    EnterpriseIdentity,
    OrganizationRole,
    Role,
    actor,
    authorize_organization,
    current_identity,
)
from app.security.secrets import redact
from app.task_types import QUEUED
from app.workers import nodes

router = APIRouter(prefix="/enterprise", dependencies=[Depends(enterprise_request)])
TokenHash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$", repr=False)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OrganizationCreate(Input):
    name: str = Field(min_length=1, max_length=200)


class AccountCreate(Input):
    actor: Actor
    kind: AccountKind
    token_sha256: TokenHash


class AccountChange(Input):
    enabled: bool


class TokenChange(Input):
    token_sha256: TokenHash


class OidcBinding(Input):
    subject: str | None = Field(max_length=255, min_length=1)


class OrganizationGrant(Input):
    role: OrganizationRole


class ProjectGrant(Input):
    role: Role


def bootstrap_only() -> None:
    if current_identity.get() is not BOOTSTRAP:
        raise PermissionDenied("This operation requires the deployment administrator")


def record(session, action, kind, resource_id, organization_id=None, project_id=None, **details):
    services.audit(
        session, actor=actor(), action=action, resource_type=kind, resource_ref=resource_id,
        project_id=project_id, request_id=request_id_var.get(), organization_id=organization_id,
        **details,
    )
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise Conflict("An identity or membership already exists or has changed") from None


def account_data(row):
    return {"id": row.id, "actor": row.actor, "kind": row.kind, "enabled": row.enabled}


def manage_org(session, organization_id):
    identity = current_identity.get()
    authorize_organization(identity, organization_id, admin=True)
    row = session.get(Organization, organization_id, with_for_update=True)
    if row is None:
        raise NotFound("Organization not found")
    if isinstance(identity, EnterpriseIdentity):
        membership = session.get(OrganizationMember, (organization_id, identity.account_id))
        if membership is None or membership.role != "admin":
            raise PermissionDenied("This account cannot manage the requested organization")
    return row


@router.post("/organizations", status_code=201)
def create_organization(session: Db, body: OrganizationCreate):
    bootstrap_only()
    row = Organization(id=new_id("org"), name=body.name)
    session.add(row)
    record(session, "organization.create", "organization", row.id, row.id)
    return {"id": row.id, "name": row.name}


@router.get("/organizations")
def list_organizations(session: Db):
    identity = current_identity.get()
    query = select(Organization).order_by(Organization.name, Organization.id)
    if isinstance(identity, EnterpriseIdentity):
        query = query.where(Organization.id.in_(identity.organizations))
    return {"items": [
        {
            "id": row.id, "name": row.name,
            "role": identity.organizations.get(row.id) if isinstance(identity, EnterpriseIdentity) else "admin",
        }
        for row in session.scalars(query)
    ]}


@router.post("/accounts", status_code=201)
def create_account(session: Db, body: AccountCreate):
    bootstrap_only()
    if body.actor in {"enterprise-bootstrap", "local-operator"}:
        raise ValidationFailed("Account name is reserved")
    row = Account(id=new_id("acct"), **body.model_dump(), enabled=True)
    session.add(row)
    record(session, "account.create", "account", row.id, subject=row.actor, kind_name=row.kind)
    return account_data(row)


@router.patch("/accounts/{account_id}")
def change_account(session: Db, account_id: str, body: AccountChange):
    bootstrap_only()
    row = session.get(Account, account_id, with_for_update=True)
    if row is None:
        raise NotFound("Account not found")
    row.enabled = body.enabled
    if not row.enabled:
        session.execute(delete(DashboardSession).where(DashboardSession.account_id == account_id))
    record(session, "account.status", "account", row.id, enabled=row.enabled)
    return account_data(row)


@router.put("/accounts/{account_id}/credential")
def rotate_credential(session: Db, account_id: str, body: TokenChange):
    bootstrap_only()
    row = session.get(Account, account_id, with_for_update=True)
    if row is None:
        raise NotFound("Account not found")
    row.token_sha256 = body.token_sha256
    record(session, "account.rotate", "account", row.id)
    return account_data(row)


@router.put("/accounts/{account_id}/oidc")
def bind_oidc(session: Db, account_id: str, body: OidcBinding):
    bootstrap_only()
    row = session.get(Account, account_id, with_for_update=True)
    if row is None or row.kind != "human":
        raise NotFound("Human account not found")
    issuer = get_settings().oidc_issuer
    if body.subject is not None and not issuer:
        raise ValidationFailed("Configure an OIDC issuer before binding a subject")
    row.oidc_issuer = issuer if body.subject is not None else None
    row.oidc_subject = body.subject
    session.execute(delete(DashboardSession).where(DashboardSession.account_id == account_id))
    record(session, "account.oidc.bind", "account", row.id, bound=body.subject is not None)
    return account_data(row)


@router.get("/organizations/{organization_id}/members")
def list_members(session: Db, organization_id: str):
    authorize_organization(current_identity.get(), organization_id, admin=True)
    rows = session.execute(
        select(OrganizationMember, Account).join(Account)
        .where(OrganizationMember.organization_id == organization_id).order_by(Account.actor)
    )
    return {"items": [{"role": member.role, **account_data(account)} for member, account in rows]}


@router.put("/organizations/{organization_id}/members/{account_id}")
def put_member(session: Db, organization_id: str, account_id: str, body: OrganizationGrant):
    manage_org(session, organization_id)
    account = session.get(Account, account_id)
    if account is None:
        raise NotFound("Account not found")
    if body.role == "admin" and account.kind != "human":
        raise ValidationFailed("Service accounts cannot administer an organization")
    member = session.get(OrganizationMember, (organization_id, account_id))
    if current_identity.get() is not BOOTSTRAP and (
        body.role == "admin" or (member is not None and member.role == "admin")
    ):
        raise PermissionDenied("Organization administrator assignments require the deployment administrator")
    if member is None:
        member = OrganizationMember(organization_id=organization_id, account_id=account_id, role=body.role)
        session.add(member)
    else:
        member.role = body.role
    record(session, "organization.member.set", "account", account_id, organization_id, role=body.role)
    return {"account_id": account_id, "role": body.role}


@router.delete("/organizations/{organization_id}/members/{account_id}", status_code=204)
def remove_member(session: Db, organization_id: str, account_id: str) -> Response:
    manage_org(session, organization_id)
    member = session.get(OrganizationMember, (organization_id, account_id))
    if member is not None:
        if member.role == "admin" and current_identity.get() is not BOOTSTRAP:
            raise PermissionDenied("Organization administrator assignments require the deployment administrator")
        session.delete(member)
        record(session, "organization.member.remove", "account", account_id, organization_id)
    return Response(status_code=204)


def manage_project(session, organization_id, project_id):
    manage_org(session, organization_id)
    project = session.get(Project, project_id)
    if project is None or project.organization_id != organization_id:
        raise NotFound("Project not found in this organization")


@router.get("/organizations/{organization_id}/projects/{project_id}/members")
def list_project_members(session: Db, organization_id: str, project_id: str):
    manage_project(session, organization_id, project_id)
    rows = session.execute(
        select(ProjectMember, Account).join(Account, ProjectMember.account_id == Account.id)
        .where(ProjectMember.project_id == project_id).order_by(Account.actor)
    )
    return {"items": [{"role": member.role, **account_data(account)} for member, account in rows]}


@router.put("/organizations/{organization_id}/projects/{project_id}/members/{account_id}")
def put_project_member(session: Db, organization_id: str, project_id: str, account_id: str, body: ProjectGrant):
    manage_project(session, organization_id, project_id)
    membership = session.get(OrganizationMember, (organization_id, account_id))
    if membership is None:
        raise NotFound("Account is not a member of this organization")
    account = session.get(Account, account_id)
    if account.kind != "human" and body.role not in {"operator", "viewer"}:
        raise ValidationFailed("Service accounts support only operator and viewer project roles")
    grant = session.get(ProjectMember, (project_id, account_id))
    if grant is None:
        grant = ProjectMember(
            organization_id=organization_id, project_id=project_id, account_id=account_id, role=body.role,
        )
        session.add(grant)
    else:
        grant.role = body.role
    record(session, "project.member.set", "account", account_id, organization_id, project_id, role=body.role)
    return {"account_id": account_id, "role": body.role}


@router.delete("/organizations/{organization_id}/projects/{project_id}/members/{account_id}", status_code=204)
def remove_project_member(session: Db, organization_id: str, project_id: str, account_id: str) -> Response:
    manage_project(session, organization_id, project_id)
    grant = session.get(ProjectMember, (project_id, account_id))
    if grant is not None:
        session.delete(grant)
        record(session, "project.member.remove", "account", account_id, organization_id, project_id)
    return Response(status_code=204)


@router.get("/organizations/{organization_id}/audit")
def organization_audit(
    session: Db, organization_id: str, project_id: str | None = None, subject: str | None = None,
    action: str | None = None, request_id: str | None = None, since: datetime | None = None,
    until: datetime | None = None, page: Annotated[int, Query(ge=1, le=10000)] = 1,
    export: bool = False,
):
    identity = current_identity.get()
    authorize_organization(identity, organization_id, admin=True)
    if project_id and session.scalar(select(Project.id).where(
        Project.id == project_id, Project.organization_id == organization_id,
    )) is None:
        raise NotFound("Project not found in this organization")
    if (since and since.tzinfo is None) or (until and until.tzinfo is None) or (since and until and since >= until):
        raise ValidationFailed("Audit time bounds must be ordered and include an offset")
    query = select(AuditLog).outerjoin(Project, Project.id == AuditLog.project_id).where(or_(
        Project.organization_id == organization_id,
        AuditLog.project_id.is_(None) & (AuditLog.details["organization_id"].as_string() == organization_id),
    ))
    for value, column in (
        (project_id, AuditLog.project_id), (subject, AuditLog.actor), (action, AuditLog.action),
        (request_id, AuditLog.request_id),
    ):
        if value is not None:
            query = query.where(column == value)
    if since:
        query = query.where(AuditLog.created_at >= since)
    if until:
        query = query.where(AuditLog.created_at < until)
    rows = session.scalars(query.order_by(AuditLog.created_at.desc(), AuditLog.id).offset((page - 1) * 100).limit(101)).all()
    items = [{
        "id": row.id, "organization_id": organization_id, "project_id": row.project_id,
        "actor": row.actor, "action": row.action, "resource_type": row.resource_type, "resource_ref": row.resource_ref,
        "request_id": row.request_id, "details": redact(row.details), "created_at": row.created_at.isoformat(),
    } for row in rows[:100]]
    if export:
        record(session, "audit.export", "organization", organization_id, organization_id, page=page)
        return Response(content="".join(json.dumps(item, ensure_ascii=False) + "\n" for item in items),
                        media_type="application/x-ndjson",
                        headers={"Content-Disposition": 'attachment; filename="audit.ndjson"'})
    return {"items": items, "has_more": len(rows) > 100}


class RunnerDrain(Input):
    draining: bool


@router.get("/organizations/{organization_id}/runner-status")
def runner_status(session: Db, organization_id: str, project_id: str):
    authorize_organization(current_identity.get(), organization_id, admin=True)
    if session.scalar(select(Project.id).where(Project.id == project_id, Project.organization_id == organization_id)) is None:
        raise NotFound("Project not found in this organization")
    backlog = session.execute(select(func.count(), func.min(AgentTask.created_at)).where(
        AgentTask.project_id == project_id, AgentTask.status == QUEUED,
    )).one()
    counts = dict((status, count) for status, count in session.execute(
        select(AgentTask.status, func.count()).where(AgentTask.project_id == project_id).group_by(AgentTask.status)
    ))
    workers = [node for node in session.scalars(select(RunnerNode).order_by(RunnerNode.id))
               if project_id in node.project_ids]
    return {
        "queued": backlog[0], "oldest_wait_seconds": max(0, (utcnow()-backlog[1]).total_seconds()) if backlog[1] else 0,
        "task_states": counts,
        "nodes": [{"id": node.id, "last_seen": node.last_seen, "online": nodes.live(node),
                   "draining": node.draining, "resources": node.resources} for node in workers],
    }


@router.put("/runner-nodes/{name}")
def drain_runner(session: Db, name: str, body: RunnerDrain):
    bootstrap_only()
    row = session.get(RunnerNode, name, with_for_update=True)
    if row is None:
        raise NotFound("Runner node not found")
    row.draining = body.draining
    record(session, "runner.drain", "runner_node", name, draining=body.draining)
    return {"id": name, "draining": body.draining}
