"""Project model configuration and an explicit provider metadata probe."""

import json
from functools import lru_cache
from time import monotonic
from typing import Annotated, Literal

import requests
from pydantic import (
    BaseModel,
    ConfigDict,
    SecretStr,
    StringConstraints,
    TypeAdapter,
    ValidationError,
)
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import NotFound
from app.core.logging import request_id_var
from app.models import ProjectModelConfig
from app.security.access import actor
from app.services import audit, get_project, lock_project

Provider = Literal["openai", "deepseek"]
SecretName = Annotated[str, StringConstraints(pattern=r"^JTP_MODEL_[A-Z0-9_]{1,48}$")]
SecretRef = Annotated[str, StringConstraints(pattern=r"^env:JTP_MODEL_[A-Z0-9_]{1,48}$")]
URLS = {
    "openai": "https://api.openai.com/v1/models",
    "deepseek": "https://api.deepseek.com/models",
}


class ConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Provider
    model: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,119}$")]
    secret_ref: SecretRef


@lru_cache(maxsize=4)
def load_secrets(raw: str) -> dict[str, SecretStr]:
    try:
        values = TypeAdapter(dict[SecretName, SecretStr]).validate_json(raw or "{}")
    except ValidationError:
        raise RuntimeError("Invalid JayTestPilot_MODEL_SECRETS configuration") from None
    for value in values.values():
        secret = value.get_secret_value()
        if not secret or not all(33 <= ord(char) <= 126 for char in secret):
            raise RuntimeError("Model credentials must contain printable non-space ASCII characters")
    return values


def credential(ref: str) -> SecretStr | None:
    settings = get_settings()
    return load_secrets(settings.model_secrets.get_secret_value()).get(ref.removeprefix("env:"))


def view(config: ProjectModelConfig | None) -> dict | None:
    if config is None:
        return None
    return {
        "project_id": config.project_id,
        "provider": config.provider,
        "model": config.model,
        "secret_ref": config.secret_ref,
        "credential_available": credential(config.secret_ref) is not None,
        "revision": config.revision,
    }


def read(session: Session, project_id: str) -> dict | None:
    get_project(session, project_id)
    return view(session.get(ProjectModelConfig, project_id))


def _audit(session: Session, project_id: str, action: str, **details) -> None:
    audit(
        session, actor=actor(), action=action, resource_type="project_model_config",
        resource_ref=project_id, project_id=project_id, request_id=request_id_var.get(), **details,
    )


def save(session: Session, project_id: str, body: ConfigInput) -> dict:
    lock_project(session, project_id)
    config = session.get(ProjectModelConfig, project_id)
    if config is None:
        config = ProjectModelConfig(project_id=project_id, revision=0)
        session.add(config)
    config.provider, config.model, config.secret_ref = body.provider, body.model, body.secret_ref
    config.revision += 1
    _audit(session, project_id, "model_config.save", provider=config.provider, revision=config.revision)
    session.commit()
    return view(config)


def _probe(provider: str, model: str, secret: SecretStr) -> str:
    started = monotonic()
    try:
        with requests.Session() as client:
            client.trust_env = False
            with client.get(
                URLS[provider], headers={"Authorization": f"Bearer {secret.get_secret_value()}"},
                allow_redirects=False, timeout=(3, 5), stream=True,
            ) as reply:
                if reply.status_code in (401, 403):
                    return "CREDENTIAL_REJECTED"
                if reply.status_code != 200:
                    return "PROVIDER_UNAVAILABLE"
                raw = bytearray()
                for chunk in reply.iter_content(8192):
                    if monotonic() - started > 10:
                        return "PROVIDER_TIMEOUT"
                    raw.extend(chunk)
                    if len(raw) > 1_048_576:
                        return "INVALID_PROVIDER_RESPONSE"
        payload = json.loads(raw)
    except requests.Timeout:
        return "PROVIDER_TIMEOUT"
    except requests.RequestException:
        return "PROVIDER_UNAVAILABLE"
    except ValueError:
        return "INVALID_PROVIDER_RESPONSE"
    models = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(models, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("id"), str) for item in models
    ):
        return "INVALID_PROVIDER_RESPONSE"
    return "AVAILABLE" if any(item["id"] == model for item in models) else "MODEL_NOT_AVAILABLE"


def probe(session: Session, project_id: str) -> dict:
    config = read(session, project_id)
    if config is None:
        raise NotFound("No model configuration exists for this project")
    session.rollback()  # Release the read transaction before contacting the provider.
    secret = credential(config["secret_ref"])
    status = "SECRET_UNAVAILABLE" if secret is None else _probe(config["provider"], config["model"], secret)
    _audit(session, project_id, "model_config.probe", provider=config["provider"], revision=config["revision"], status=status)
    session.commit()
    return {"status": status, "provider": config["provider"], "model": config["model"], "revision": config["revision"]}
