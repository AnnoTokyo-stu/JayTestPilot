"""Enterprise access events using the shared audit log."""

from app import services
from app.core.logging import request_id_var
from app.db import get_sessionmaker
from app.models import Project
from app.security.access import EnterpriseIdentity


def record_access(identity: EnterpriseIdentity, project_id: str | None, route: str, *, outcome: str) -> None:
    with get_sessionmaker()() as session:
        project = session.get(Project, project_id) if project_id else None
        if project and project.organization_id in identity.organizations:
            organization_id = project.organization_id
        else:
            organization_id = next(iter(identity.organizations)) if len(identity.organizations) == 1 else None
            project = None
        services.audit(
            session, actor=identity.actor, action="access.denied" if outcome != "OK" else "evidence.read",
            resource_type="route", resource_ref=route, project_id=project.id if project else None,
            organization_id=organization_id, request_id=request_id_var.get(), outcome=outcome,
        )
        session.commit()
