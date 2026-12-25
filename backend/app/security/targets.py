"""Operator grants for dedicated, internal Compose targets."""

import hashlib
import json
from datetime import UTC, datetime
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.core.errors import TargetNotAuthorized

HTTP = {"http://sut-a:8001", "http://sut-b:8001"}
WEB = "http://ui-sut:3000"


class Grant(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    project_id: str = Field(min_length=1)
    environment_id: str = Field(min_length=1)
    environment_version: int = Field(ge=1)
    revision: int = Field(ge=1)
    network: str = Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")
    engines: list[Literal["api", "web", "postman", "jmeter", "performance"]] = Field(min_length=1)
    expires_at: datetime
    max_units: int = Field(ge=1, le=10000)
    writes: bool = False
    credential_env: str | None = Field(default=None, pattern=r"^JTP_PILOT_[A-Z0-9_]+$")


def lookup(origin):
    if origin in HTTP or origin == WEB:
        return None
    raw = get_settings().target_grants.get_secret_value()
    try:
        grants = json.loads(raw or "{}")
        if not isinstance(grants, dict):
            raise ValueError
        if origin not in grants:
            return None
        parts = urlsplit(origin)
        if (not parts.hostname or not parts.port or parts.scheme != "http"
                or origin != f"http://{parts.hostname}:{parts.port}"
                or not parts.hostname.startswith("pilot-")
                or not parts.hostname.replace("-", "").isalnum() or not parts.hostname.isascii()):
            raise ValueError
        grant = Grant.model_validate_json(json.dumps(grants[origin]))
        if grant.expires_at.tzinfo is None:
            raise ValueError
        return grant
    except ValueError:
        raise TargetNotAuthorized("Invalid deployment target grant") from None


def binding(origin):
    grant = lookup(origin)
    if grant is None:
        return {}
    digest = hashlib.sha256(grant.model_dump_json().encode()).hexdigest()
    return {"target_grant_sha256": digest}


def authorize(env, engine, *, units=1, writes=False):
    origin = env.base_url.rstrip("/")
    if urlsplit(origin).netloc not in env.allowed_hosts or not getattr(env, "enabled", True):
        raise TargetNotAuthorized("Target not enabled in this environment")
    if (origin == WEB if engine == "web" else origin in HTTP):
        return
    grant = lookup(origin)
    if not grant:
        raise TargetNotAuthorized("No deployment grant for this target")
    eid = getattr(env, "environment_id", None) or env.id
    version = getattr(env, "environment_version", None) or env.version
    if (grant.project_id != env.project_id or grant.environment_id != eid
            or grant.environment_version != version or engine not in grant.engines
            or grant.expires_at <= datetime.now(UTC) or not 1 <= units <= grant.max_units
            or (writes and not (grant.writes and env.allow_dynamic_actions))):
        raise TargetNotAuthorized("Target grant missing, expired or outside approved scope")


def network(origin):
    settings = get_settings()
    builtins = {"http://sut-a:8001": settings.runner_network_a,
                "http://sut-b:8001": settings.runner_network_b, WEB: settings.runner_network_web}
    if origin in builtins:
        return builtins[origin]
    grant = lookup(origin)
    if not grant or grant.expires_at <= datetime.now(UTC):
        raise TargetNotAuthorized("No active Runner network grant")
    return grant.network


def credential(origin):
    if origin in HTTP:
        return "JTP_SYNTHETIC_TOKEN_A" if origin == "http://sut-a:8001" else "JTP_SYNTHETIC_TOKEN_B"
    grant = lookup(origin)
    return grant.credential_env if grant else None
