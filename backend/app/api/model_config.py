from fastapi import APIRouter

from app import model_config
from app.api.v1 import Db

router = APIRouter(prefix="/model-config")


@router.get("/{project_id}")
def read(session: Db, project_id: str):
    return {"configuration": model_config.read(session, project_id)}


@router.put("/{project_id}")
def save(session: Db, project_id: str, body: model_config.ConfigInput):
    return model_config.save(session, project_id, body)


@router.post("/{project_id}/probe")
def probe(session: Db, project_id: str):
    return model_config.probe(session, project_id)
