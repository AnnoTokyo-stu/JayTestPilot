"""Project-scoped CI reporting with separate credentials for each source."""

import hashlib
import hmac
import uuid
from functools import lru_cache
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator
from sqlalchemy import select

from app import services
from app.api.access import header_token
from app.api.v1 import Db
from app.core.config import get_settings
from app.core.errors import (
    AuthenticationRequired,
    IdempotencyConflict,
    ProjectScopeMismatch,
    ValidationFailed,
)
from app.core.logging import request_id_var
from app.models import CiBuild, ExecutionRun
from app.security.access import EnterpriseIdentity, authenticate, authorize, require_default_project

router = APIRouter()
ingress = APIRouter()

Platform = Literal["github", "jenkins"]
Status = Literal["PENDING", "PASSED", "FAILED", "CANCELLED", "ERROR"]
BuildKey = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_.-]{1,128}$")]
Link = Annotated[str, Field(max_length=1000)]
Count = Annotated[int, Field(ge=0, le=1_000_000)]


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=32)
    platform: Platform
    pipeline: str = Field(min_length=1, max_length=160)
    host: str = Field(pattern=r"^[a-z0-9.-]+(?::[0-9]{1,5})?$")
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    account_id: str | None = Field(default=None, max_length=32)


@lru_cache(maxsize=8)
def sources(raw: str) -> dict[str, Source]:
    return TypeAdapter(dict[str, Source]).validate_json(raw or "{}")


def source_for(source: str, request: Request) -> tuple[Source, str]:
    settings = get_settings()
    binding = sources(settings.ci_sources.get_secret_value()).get(source)
    token = header_token(request)
    if binding is None or token is None:
        raise AuthenticationRequired("Invalid CI reporting credential")
    if settings.access_mode == "enterprise":
        identity = authenticate(token, audience="ci")
        if not isinstance(identity, EnterpriseIdentity) or binding.account_id != identity.account_id:
            raise AuthenticationRequired("Invalid CI reporting credential")
        authorize(identity, "operate", binding.project_id)
        return binding, identity.actor
    if not binding.sha256 or not hmac.compare_digest(
        binding.sha256, hashlib.sha256(token.encode()).hexdigest()
    ):
        raise AuthenticationRequired("Invalid CI reporting credential")
    require_default_project(binding.project_id)
    return binding, f"ci:{source}"


class TestCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tests: Count
    failures: Count
    errors: Count
    skipped: Count

    @model_validator(mode="after")
    def valid_total(self) -> Self:
        if self.failures + self.errors + self.skipped > self.tests:
            raise ValueError("JUnit totals are inconsistent")
        return self


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(min_length=1, max_length=32)
    platform: Platform
    pipeline: str = Field(min_length=1, max_length=160)
    build: BuildKey
    attempt: int = Field(default=1, ge=1, le=100_000)
    commit: str = Field(pattern=r"^[a-fA-F0-9]{7,64}$")
    status: Status
    build_url: Link
    evidence_url: Link | None = None
    junit: TestCounts | None = None
    run_id: str | None = Field(default=None, max_length=32)


def allowed_link(url: str, host: str) -> bool:
    if any(char.isspace() or ord(char) < 32 for char in url) or "\\" in url:
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme == "https" and parts.netloc.lower() == host and not parts.username


def build_data(row: CiBuild) -> dict:
    return {"id": row.id, "source": row.source, "updated_at": row.updated_at, **row.result}


@ingress.post("/ci-sources/{source}/builds")
def report(
    source: str, data: Report, session: Db, access: Annotated[tuple[Source, str], Depends(source_for)],
):
    binding, reporter = access
    if (data.project_id, data.platform, data.pipeline) != (
        binding.project_id, binding.platform, binding.pipeline
    ):
        raise ProjectScopeMismatch("CI report does not match its configured source")
    if not allowed_link(data.build_url, binding.host) or (
        data.evidence_url and not allowed_link(data.evidence_url, binding.host)
    ):
        raise ValidationFailed("CI links must use the configured HTTPS host")
    if data.status == "PENDING" and (data.junit or data.evidence_url or data.run_id):
        raise ValidationFailed("Pending builds do not contain final results")
    if data.status == "PASSED" and data.junit and (data.junit.failures or data.junit.errors):
        raise ValidationFailed("Passed builds cannot contain JUnit failures or errors")
    services.lock_project(session, data.project_id)
    if data.run_id:
        run = session.get(ExecutionRun, data.run_id)
        if not run or run.project_id != data.project_id:
            raise ProjectScopeMismatch("Run does not belong to the CI project")
    payload = data.model_dump(mode="json")
    row = session.scalar(select(CiBuild).where(
        CiBuild.project_id == data.project_id, CiBuild.source == source,
        CiBuild.build == data.build, CiBuild.attempt == data.attempt,
    ))
    if row:
        if row.result == payload:
            return build_data(row)
        same_build = all(row.result[key] == payload[key] for key in ("commit", "build_url"))
        if not same_build or row.result["status"] != "PENDING":
            raise IdempotencyConflict("CI build already has a different report")
        row.result = payload
    else:
        row = CiBuild(
            id=uuid.uuid4().hex, project_id=data.project_id, source=source,
            build=data.build, attempt=data.attempt, result=payload,
        )
        session.add(row)
    services.audit(
        session, actor=reporter, action="ci.report", resource_type="ci_build",
        resource_ref=row.id, project_id=data.project_id, request_id=request_id_var.get(),
        status=data.status,
    )
    session.commit()
    return build_data(row)


@router.get("/ci-builds")
def builds(session: Db, project_id: str, page: Annotated[int, Query(ge=1, le=10_000)] = 1):
    services.get_project(session, project_id)
    rows = list(session.scalars(select(CiBuild).where(CiBuild.project_id == project_id)
        .order_by(CiBuild.updated_at.desc(), CiBuild.id).offset((page - 1) * 25).limit(26)))
    return {"items": [build_data(row) for row in rows[:25]], "has_more": len(rows) > 25}
