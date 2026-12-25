"""Import and inspect project-scoped collaboration benchmark evidence."""

from fastapi import APIRouter
from sqlalchemy import select

from app import collaboration, services
from app.api.v1 import Db
from app.core.errors import NotFound
from app.core.logging import request_id_var
from app.flow_compile import canonical, sha256
from app.models import CollaborationRound
from app.security.access import actor

router = APIRouter(prefix="/collaboration-rounds")


def summary(row: CollaborationRound):
    return {
        "id": row.id, "digest": row.digest, "created_at": row.created_at,
        **row.metadata_json, **{key: value for key, value in row.result.items() if key != "rows"},
    }


@router.post("", status_code=201)
def import_round(session: Db, project_id: str, body: collaboration.Round):
    services.lock_project(session, project_id)
    payload = body.model_dump()
    payload["pairs"].sort(key=lambda pair: (pair["key"], pair["repeat"]))
    digest = sha256(canonical(payload))
    existing = session.scalar(select(CollaborationRound).where(
        CollaborationRound.project_id == project_id, CollaborationRound.digest == digest,
    ))
    if existing:
        return summary(existing)
    scored = collaboration.compare(body)
    record = CollaborationRound(
        id=services.new_id("collab"), project_id=project_id, digest=digest,
        metadata_json=body.model_dump(exclude={"pairs"}), result=scored,
    )
    session.add(record)
    services.audit(
        session, actor=actor(), action="collaboration.import", resource_type="collaboration_round",
        resource_ref=record.id, project_id=project_id, request_id=request_id_var.get(),
        dataset=body.dataset, digest=digest,
    )
    session.commit()
    return summary(record)


@router.get("")
def rounds(session: Db, project_id: str):
    services.get_project(session, project_id)
    rows = session.scalars(select(CollaborationRound).where(CollaborationRound.project_id == project_id)
                           .order_by(CollaborationRound.created_at.desc(), CollaborationRound.id).limit(25))
    return {"items": [summary(row) for row in rows]}


@router.get("/{round_id}")
def detail(session: Db, project_id: str, round_id: str):
    row = session.scalar(select(CollaborationRound).where(
        CollaborationRound.project_id == project_id, CollaborationRound.id == round_id,
    ))
    if not row:
        raise NotFound("Collaboration round not found")
    return {**summary(row), "rows": row.result["rows"]}
