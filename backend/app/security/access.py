"""Deployment and enterprise identities shared by REST, MCP, CI and Worker."""

from contextvars import ContextVar
from functools import lru_cache
from hashlib import sha256
from hmac import compare_digest
from re import fullmatch
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AuthenticationRequired, PermissionDenied, ProjectScopeMismatch
from app.db import get_sessionmaker, utcnow
from app.models import (
    DEFAULT_ORGANIZATION_ID,
    Account,
    DashboardSession,
    OrganizationMember,
    Project,
    ProjectMember,
)

Role = Literal["admin", "operator", "reviewer", "viewer"]
Action = Literal["read", "operate", "review", "admin"]
AccountKind = Literal["human", "mcp", "ci", "runner"]
OrganizationRole = Literal["admin", "member"]
Actor = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.@-]{1,80}$")]
ProjectId = Annotated[str, StringConstraints(pattern=r"^proj_[a-zA-Z0-9]+$")]


class Identity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    actor: Actor
    role: Role
    projects: tuple[ProjectId, ...] = ()

    @property
    def project_scope(self) -> tuple[str, ...] | None:
        return None if self.role == "admin" else self.projects


class EnterpriseIdentity(Identity):
    account_id: str
    organizations: dict[str, OrganizationRole] = Field(default_factory=dict)
    project_roles: dict[str, Role] = Field(default_factory=dict)

    @property
    def project_scope(self) -> tuple[str, ...]:
        return tuple(self.project_roles)


class Grant(Identity):
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$", repr=False)


BOOTSTRAP = Identity(actor="enterprise-bootstrap", role="admin")
LOCAL = Identity(actor="local-operator", role="admin")
MCP_LOCAL = Identity(actor="mcp", role="admin")
current_identity: ContextVar[Identity] = ContextVar("current_identity", default=LOCAL)
PERMISSIONS: dict[Role, frozenset[Action]] = {
    "admin": frozenset({"read", "operate", "review", "admin"}),
    "operator": frozenset({"read", "operate"}),
    "reviewer": frozenset({"read", "review"}),
    "viewer": frozenset({"read"}),
}


@lru_cache(maxsize=4)
def grants(raw: str) -> tuple[Grant, ...]:
    try:
        values = TypeAdapter(tuple[Grant, ...]).validate_json(raw)
    except ValidationError:
        raise RuntimeError("Invalid JayTestPilot_ACCESS_GRANTS configuration") from None
    if (
        not any(value.role == "admin" for value in values)
        or len({value.actor for value in values}) != len(values)
        or len({value.sha256 for value in values}) != len(values)
        or any(not value.projects for value in values if value.role != "admin")
    ):
        raise RuntimeError("Access grants need unique identities and an admin; scope each non-admin")
    return values


def token_digest(token: str | None) -> str | None:
    if token and fullmatch(r"[A-Za-z0-9_-]{32,512}", token):
        return sha256(token.encode("ascii")).hexdigest()
    return None


def enterprise_identity(
    session: Session, digest: str, audience: AccountKind, *, browser: bool = False,
) -> EnterpriseIdentity:
    statement = select(Account).where(Account.enabled.is_(True), Account.kind == audience)
    account = session.scalar(statement.where(Account.token_sha256 == digest))
    issuer = get_settings().oidc_issuer
    if account is None and browser and audience == "human" and issuer:
        account = session.scalar(statement.join(DashboardSession).where(
            DashboardSession.token_hash == digest, DashboardSession.expires_at > utcnow(),
            DashboardSession.issuer == issuer, Account.oidc_issuer == issuer,
        ))
    if account is None:
        raise AuthenticationRequired("A valid access token is required")
    memberships = session.execute(
        select(OrganizationMember.organization_id, OrganizationMember.role)
        .where(OrganizationMember.account_id == account.id)
    )
    organizations = {organization_id: role for organization_id, role in memberships}
    project_roles = {}
    if audience == "human":
        managed = [org for org, role in organizations.items() if role == "admin"]
        if managed:
            project_roles = dict.fromkeys(session.scalars(
                select(Project.id).where(Project.organization_id.in_(managed))
            ), "admin")
    for project, role in session.execute(
        select(ProjectMember.project_id, ProjectMember.role)
        .join(
            OrganizationMember,
            (OrganizationMember.organization_id == ProjectMember.organization_id)
            & (OrganizationMember.account_id == ProjectMember.account_id),
        ).where(ProjectMember.account_id == account.id)
    ):
        if audience == "human" or role in {"operator", "viewer"}:
            project_roles.setdefault(project, role)
    return EnterpriseIdentity(
        actor=account.actor, account_id=account.id, role="viewer", organizations=organizations,
        project_roles=project_roles,
    )


def authenticate(
    token: str | None, *, local: Identity = LOCAL, audience: AccountKind = "human",
    allow_bootstrap: bool = False, browser: bool = False,
) -> Identity:
    settings = get_settings()
    if settings.access_mode == "local":
        return local
    digest = token_digest(token)
    if digest and settings.access_mode == "enterprise":
        expected = settings.enterprise_bootstrap_sha256.get_secret_value()
        if expected and compare_digest(digest, expected):
            if allow_bootstrap:
                return BOOTSTRAP
            raise AuthenticationRequired("A valid account token is required")
        with get_sessionmaker()() as session:
            return enterprise_identity(session, digest, audience, browser=browser)
    if digest:
        for value in grants(settings.access_grants.get_secret_value()):
            if compare_digest(digest, value.sha256):
                return Identity(actor=value.actor, role=value.role, projects=value.projects)
    raise AuthenticationRequired("A valid access token is required")


def authorize_organization(identity: Identity, organization_id: str, *, admin: bool = False) -> None:
    role = identity.organizations.get(organization_id) if isinstance(identity, EnterpriseIdentity) else None
    if identity is not BOOTSTRAP and (role is None or (admin and role != "admin")):
        raise PermissionDenied("This account cannot manage the requested organization")


def require_default_project(project_id: str | None) -> None:
    if project_id is None:
        return
    with get_sessionmaker()() as session:
        organization_id = session.scalar(select(Project.organization_id).where(Project.id == project_id))
    if organization_id is not None and organization_id != DEFAULT_ORGANIZATION_ID:
        raise ProjectScopeMismatch("This operation requires an assigned project")


def runner_project_ids(session: Session):
    settings = get_settings()
    if settings.access_mode != "enterprise":
        return select(Project.id).where(Project.organization_id == DEFAULT_ORGANIZATION_ID)
    digest = token_digest(settings.runner_token.get_secret_value())
    if digest is None:
        return ()
    try:
        identity = enterprise_identity(session, digest, "runner")
    except AuthenticationRequired:
        return ()
    return tuple(project for project, role in identity.project_roles.items() if role == "operator")


def runner_can_claim(session: Session, project_id: str) -> bool:
    return session.scalar(select(Project.id).where(
        Project.id == project_id, Project.id.in_(runner_project_ids(session)),
    )) is not None


def authorize(
    identity: Identity, action: Action, project_id: str | None = None, *, scoped: bool = True
) -> None:
    if isinstance(identity, EnterpriseIdentity):
        if not scoped:
            return
        role = identity.project_roles.get(project_id) if project_id is not None else None
        if role is None:
            raise ProjectScopeMismatch("This operation requires an assigned project")
    else:
        role = identity.role
    if action not in PERMISSIONS[role]:
        raise PermissionDenied("This role cannot perform the requested operation")
    scope = identity.project_scope
    if scoped and scope is not None and project_id not in scope:
        raise ProjectScopeMismatch("This operation requires an assigned project")


def actor() -> str:
    return current_identity.get().actor
