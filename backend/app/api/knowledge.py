"""Operator routes for versioned project knowledge."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app import knowledge, knowledge_materials
from app.api.v1 import Db
from app.core.errors import NotFound
from app.core.logging import request_id_var
from app.security.access import actor

router = APIRouter(prefix="/knowledge")
Page = Annotated[int, Query(ge=1)]


def _audit_context():
    return {"actor": actor(), "request_id": request_id_var.get()}


@router.get("/assets")
def assets(session: Db, project_id: str, kind: knowledge.Kind, page: Page = 1):
    return knowledge.list_assets(session, project_id, kind, page)


@router.get("/sources")
def sources(session: Db, project_id: str, page: Page = 1):
    return knowledge.list_sources(session, project_id, page=page)


@router.post("/sources")
def index_source(session: Db, body: knowledge.IndexRequest):
    return knowledge.index_asset(session, body, **_audit_context())


@router.post("/materials", status_code=201)
def import_material(session: Db, project_id: str, body: knowledge_materials.Import):
    asset = knowledge_materials.import_asset(session, project_id, body)
    return knowledge.index_asset(
        session, knowledge.IndexRequest(project_id=project_id, kind=asset.kind, asset_id=asset.id),
        **_audit_context(),
    )


@router.get("/materials/{material_id}")
def material(session: Db, project_id: str, material_id: str):
    item = knowledge_materials.detail(session, project_id, material_id)
    return {"id": item.id, "kind": item.kind, "source": item.source, "revision": item.revision,
            "digest": item.digest, "payload": item.payload}


@router.get("/materials/{material_id}/image")
def material_image(session: Db, project_id: str, material_id: str):
    item = knowledge_materials.detail(session, project_id, material_id)
    if item.image is None:
        raise NotFound("该资料没有截图")
    return Response(item.image, media_type="image/png", headers={
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store",
    })


@router.get("/sources/{source_id}")
def source(session: Db, project_id: str, source_id: str):
    return knowledge.detail(session, project_id, source_id)


@router.post("/sources/{source_id}/review")
def review_source(session: Db, project_id: str, source_id: str, body: knowledge.ReviewRequest):
    return knowledge.review(session, project_id, source_id, body, **_audit_context())


@router.post("/search")
def search(session: Db, body: knowledge.SearchRequest):
    return knowledge.search(session, body)
