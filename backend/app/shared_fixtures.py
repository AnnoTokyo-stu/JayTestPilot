"""Project-scoped fixture revisions, human review and explicit preflight bindings."""

from pydantic import Field, JsonValue
from sqlalchemy import func, select

from app import services
from app.core.errors import (
    ApprovalRequired,
    Conflict,
    NotFound,
    ProjectScopeMismatch,
    ValidationFailed,
)
from app.core.ids import new_id
from app.db import utcnow
from app.flow_compile import canonical, sha256
from app.flow_contract import ReviewCreate, StrictModel
from app.models import SharedFixture
from app.schemas import AssetText
from app.security.secrets import redact, reject_plaintext_in_variables


class FixtureCreate(StrictModel):
    project_id: AssetText
    name: AssetText
    values: dict[AssetText, JsonValue] = Field(min_length=1, max_length=40)


def _digest(fixture):
    return sha256(
        canonical(
            {
                "project_id": fixture.project_id,
                "name": fixture.name,
                "revision": fixture.revision,
                "values": fixture.values,
            }
        )
    )


def _audit(session, fixture, action, actor, request_id):
    services.audit(
        session,
        actor=actor,
        request_id=request_id,
        action=action,
        resource_type="shared_fixture",
        resource_ref=fixture.id,
        project_id=fixture.project_id,
        revision=fixture.revision,
        digest=fixture.digest,
        status=fixture.review_status,
    )


def create(session, body: FixtureCreate, *, actor, request_id):
    reject_plaintext_in_variables(body.values)
    if redact(body.values) != body.values:
        raise ValidationFailed("shared fixtures cannot contain sensitive fields")
    try:
        size = len(canonical(body.values))
    except (ValueError, RecursionError) as exc:
        raise ValidationFailed("shared fixture values must be finite JSON") from exc
    if size > 65_536:
        raise ValidationFailed("shared fixture exceeds the JSON size limit")
    services.lock_project(session, body.project_id)
    revision = session.scalar(
        select(func.max(SharedFixture.revision)).where(
            SharedFixture.project_id == body.project_id,
            SharedFixture.name == body.name,
        )
    )
    fixture = SharedFixture(
        id=new_id("fixv"),
        revision=(revision or 0) + 1,
        review_status="DRAFT",
        **body.model_dump(),
    )
    fixture.digest = _digest(fixture)
    session.add(fixture)
    _audit(session, fixture, "shared_fixture.create", actor, request_id)
    session.commit()
    return fixture_out(fixture, include_values=True)


def get(session, project_id, version_id):
    fixture = session.get(SharedFixture, version_id)
    if fixture is None:
        raise NotFound("shared fixture version not found")
    if fixture.project_id != project_id:
        raise ProjectScopeMismatch("shared fixture belongs to another project")
    return fixture


def fixture_out(fixture, *, include_values=False):
    result = {
        "id": fixture.id,
        "project_id": fixture.project_id,
        "name": fixture.name,
        "revision": fixture.revision,
        "digest": fixture.digest,
        "review_status": fixture.review_status,
        "reviewed_by": fixture.reviewed_by,
        "reviewed_at": fixture.reviewed_at.isoformat() if fixture.reviewed_at else None,
        "created_at": fixture.created_at.isoformat(),
    }
    if include_values:
        result.update(values=fixture.values, review_note=fixture.review_note)
    return result


def list_fixtures(session, project_id, page=1, page_size=20):
    services.get_project(session, project_id)
    scope = SharedFixture.project_id == project_id
    rows = session.scalars(
        select(SharedFixture)
        .where(scope)
        .order_by(SharedFixture.name, SharedFixture.revision.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    total = session.scalar(select(func.count()).select_from(SharedFixture).where(scope))
    return {
        "items": [fixture_out(row) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total,
    }


def review(session, project_id, version_id, body: ReviewCreate, *, actor, request_id):
    services.lock_project(session, project_id)
    fixture = get(session, project_id, version_id)
    if body.digest != fixture.digest or fixture.digest != _digest(fixture):
        raise Conflict("review requires the exact fixture digest")
    status = "APPROVED" if body.decision == "APPROVE" else "REJECTED"
    if fixture.review_status == status and fixture.review_note == body.note:
        return fixture_out(fixture, include_values=True)
    if fixture.review_status != "DRAFT":
        raise Conflict("shared fixture version has already been reviewed")
    fixture.review_status, fixture.reviewed_by, fixture.reviewed_at = status, actor, utcnow()
    fixture.review_note = body.note
    _audit(session, fixture, "shared_fixture.review", actor, request_id)
    session.commit()
    return fixture_out(fixture, include_values=True)


def resolve(session, flow, requested):
    if not requested:
        return {}, {}
    used = {
        binding["name"]
        for step in flow.steps
        for binding in step["inputs"].values()
        if binding["source"] == "fixture"
    }
    if requested.keys() - used:
        raise ValidationFailed("shared fixture binding must target a named fixture input")
    values, frozen = {}, {}
    for alias, binding in requested.items():
        fixture = get(session, flow.project_id, binding.version_id)
        if fixture.review_status != "APPROVED" or fixture.digest != _digest(fixture):
            raise ApprovalRequired("binding requires an approved shared fixture version")
        if binding.key not in fixture.values:
            raise ValidationFailed("shared fixture key is missing", binding=alias)
        values[alias] = fixture.values[binding.key]
        frozen[alias] = {
            "version_id": fixture.id,
            "name": fixture.name,
            "revision": fixture.revision,
            "key": binding.key,
            "digest": fixture.digest,
        }
    return values, frozen
