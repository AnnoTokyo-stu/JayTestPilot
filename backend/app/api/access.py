"""REST authorization and passwordless Dashboard session."""

from asyncio import to_thread
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app import services
from app.core.config import get_settings
from app.core.errors import (
    AuthenticationRequired,
    DomainError,
    PermissionDenied,
    ProjectScopeMismatch,
)
from app.core.logging import request_id_var
from app.db import session_scope
from app.models import DashboardSession
from app.security import audit_events, oidc
from app.security.access import (
    Action,
    EnterpriseIdentity,
    authenticate,
    authorize,
    current_identity,
    require_default_project,
    token_digest,
)

router = APIRouter(prefix="/access")
SESSION = "jtp_access"
OIDC_STATE = "jtp_oidc_browser"
DbSession = Annotated[Session, Depends(session_scope)]

ADMIN_PATHS = {"/projects", "/projects/{project_id}/environments", "/environments/{environment_id}"}
GLOBAL_READS = {"/projects", "/skills/templates"}


def header_token(request: Request) -> str | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    return value.strip() if scheme.lower() == "bearer" else None


def require_same_origin(request: Request) -> None:
    if request.headers.get("sec-fetch-site") != "same-origin":
        raise PermissionDenied("Dashboard session changes require a same-origin request")


async def request_project(request: Request) -> str | None:
    values = request.query_params.getlist("project_id")
    path_project = request.path_params.get("project_id")
    if path_project:
        values.append(path_project)
    if request.method not in {"GET", "HEAD"}:
        try:
            body = await request.json()
        except ValueError:
            body = None
        if isinstance(body, dict) and "project_id" in body:
            value = body["project_id"]
            if not isinstance(value, str):
                raise ProjectScopeMismatch("Project context is invalid")
            values.append(value)
    if len(set(values)) > 1:
        raise ProjectScopeMismatch("Project context is inconsistent")
    return values[0] if values else None


async def authorized_request(request: Request):
    uses_header = "authorization" in request.headers
    mode = get_settings().access_mode
    token = header_token(request) if uses_header else request.cookies.get(SESSION)
    identity = await to_thread(authenticate, token, browser=not uses_header)
    project_id = await request_project(request)
    if mode != "local":
        is_read = request.method in {"GET", "HEAD"}
        if not is_read and not uses_header:
            require_same_origin(request)
        path = request.scope["route"].path.removeprefix("/api/v1")
        action: Action = "operate"
        if path.startswith("/model-config") or (not is_read and path in ADMIN_PATHS):
            action = "admin"
        elif is_read or path == "/knowledge/search":
            action = "read"
        elif path.endswith(("/review", "/approve", "/bill")) or (
            path.startswith("/defects/") and path.endswith(("/issue", "/close", "/publish", "/sync"))
        ):
            action = "review"
        global_read = is_read and (
            path in GLOBAL_READS or (mode == "enterprise" and path == "/tasks" and project_id is None)
        )
        create_enterprise_project = mode == "enterprise" and not is_read and path == "/projects"
        try:
            authorize(identity, action, project_id, scoped=not (global_read or create_enterprise_project))
        except (PermissionDenied, ProjectScopeMismatch) as exc:
            if isinstance(identity, EnterpriseIdentity):
                await to_thread(audit_events.record_access, identity, project_id, path, outcome=exc.code)
            raise
    if mode != "enterprise":
        await to_thread(require_default_project, project_id)
    context = current_identity.set(identity)
    try:
        yield
    except DomainError as exc:
        if isinstance(identity, EnterpriseIdentity) and exc.status == 403:
            await to_thread(audit_events.record_access, identity, project_id, path, outcome=exc.code)
        raise
    else:
        if isinstance(identity, EnterpriseIdentity) and is_read and path.startswith("/test-runs/") and (
            "/evidence/" in path or "/attachments/" in path
        ):
            await to_thread(audit_events.record_access, identity, project_id, path, outcome="OK")
    finally:
        current_identity.reset(context)


async def enterprise_request(request: Request):
    if get_settings().access_mode != "enterprise":
        raise PermissionDenied("Enterprise access mode is required")
    uses_header = "authorization" in request.headers
    if request.method not in {"GET", "HEAD"} and not uses_header:
        require_same_origin(request)
    token = header_token(request) if uses_header else request.cookies.get(SESSION)
    identity = await to_thread(authenticate, token, allow_bootstrap=uses_header, browser=not uses_header)
    context = current_identity.set(identity)
    try:
        yield
    finally:
        current_identity.reset(context)


def session_info(request: Request) -> dict:
    mode = get_settings().access_mode
    try:
        uses_header = "authorization" in request.headers
        token = header_token(request) if uses_header else request.cookies.get(SESSION)
        identity = authenticate(token, browser=not uses_header)
    except AuthenticationRequired:
        return {"mode": mode, "authenticated": False, "actor": None, "role": None, "oidc": oidc.enabled()}
    result = {"mode": mode, "authenticated": True, "actor": identity.actor, "role": identity.role}
    if isinstance(identity, EnterpriseIdentity):
        result["role"] = None
        result["project_roles"] = identity.project_roles
    return result


@router.get("/session")
def get_session(request: Request, response: Response) -> dict:
    response.headers["Cache-Control"] = "no-store"
    return session_info(request)


@router.post("/session", status_code=204)
def start_session(request: Request, response: Response) -> None:
    require_same_origin(request)
    if get_settings().access_mode != "local":
        token = header_token(request)
        authenticate(token)
        response.set_cookie(
            SESSION, token, path="/api/v1", httponly=True, samesite="strict",
            secure=request.url.scheme == "https",
        )
    response.headers["Cache-Control"] = "no-store"


@router.delete("/session", status_code=204)
def end_session(request: Request, response: Response, session: DbSession) -> None:
    require_same_origin(request)
    digest = token_digest(request.cookies.get(SESSION))
    if get_settings().access_mode == "enterprise" and digest:
        row = session.get(DashboardSession, digest)
        if row is not None:
            session.delete(row)
            session.commit()
    response.delete_cookie(SESSION, path="/api/v1", httponly=True, samesite="strict")
    response.headers["Cache-Control"] = "no-store"


@router.get("/oidc/start")
def start_oidc(session: DbSession):
    url, browser = oidc.begin(session)
    response = RedirectResponse(url, status_code=303, headers={"Cache-Control": "no-store"})
    response.set_cookie(OIDC_STATE, browser, httponly=True, samesite="lax",
        secure=get_settings().oidc_redirect_uri.startswith("https:"),
        max_age=300, path="/api/v1/access/oidc")
    return response


@router.get("/oidc/callback")
def oidc_callback(session: DbSession, request: Request, state: Annotated[str, Query(max_length=512)],
                  code: Annotated[str, Query(max_length=4096)]):
    token, expires, account = oidc.complete(session, state, request.cookies.get(OIDC_STATE), code)
    services.audit(session, actor=account.actor, action="session.oidc.login", resource_type="account",
                   resource_ref=account.id, request_id=request_id_var.get())
    session.commit()
    response = RedirectResponse("/", status_code=303, headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
    })
    response.delete_cookie(OIDC_STATE, path="/api/v1/access/oidc")
    response.set_cookie(SESSION, token, expires=expires, path="/api/v1", httponly=True, samesite="lax",
        secure=get_settings().oidc_redirect_uri.startswith("https:"))
    return response
