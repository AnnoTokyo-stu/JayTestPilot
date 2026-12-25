"""Reusable, explicitly approved Postman versions for serial plans."""

from sqlalchemy import select

from app.core.errors import ApprovalRequired, Conflict, ValidationFailed
from app.models import AuditLog
from app.native_inputs import NativeInput


def resolve(session, project_id, version_id, environment_id, digest=None, *, lock=False):
    from app.api.compatibility import checked, scoped, validate

    row = scoped(session, project_id, version_id, lock=lock)
    if row.state != "PLAN_APPROVED" or row.cancel_requested or row.approved_digest != row.digest:
        raise ApprovalRequired("Approve this frozen collection for plan reuse")
    if digest is not None and digest != row.digest:
        raise ApprovalRequired("Collection approval digest changed")
    snapshot = validate(session, row)
    if snapshot.environment_id != environment_id:
        raise ValidationFailed("Collection environment differs from the approved version")
    data = NativeInput.model_validate(row.inputs)
    if data.kind != "postman" or data.index is not None or data.manifest() != {
        "project_id": project_id, "environment_id": environment_id, **row.parameters
    }:
        raise Conflict("Frozen collection inputs changed")
    payload = checked(data, snapshot)
    if payload["writes"]:
        raise ApprovalRequired("Plans require read-only collections")
    return row, snapshot, payload


def approved_entry(session, project_id, item, binding):
    if item["version_id"] != binding.artifact_id:
        raise ValidationFailed("Select the exact frozen collection")
    row, snapshot, _ = resolve(session, project_id, binding.artifact_id, item["environment_id"], binding.digest)
    review = session.scalar(select(AuditLog).filter_by(
        project_id=project_id, resource_type="compatibility_run",
        resource_ref=row.id, action="compatibility.approve_plan",
    ))
    if not review or review.details.get("digest") != row.digest:
        raise ApprovalRequired("Missing collection approval record")
    entry = {
        **item, "name": "Postman " + row.asset_id, "asset_id": row.asset_id,
        "artifact_id": row.id, "approval_digest": row.digest,
        "script_sha256": row.parameters["asset_sha256"],
        "data_sha256": row.parameters["data_sha256"],
        "parameters_sha256": row.parameters["parameters_sha256"],
        "environment_snapshot_id": snapshot.id, "environment_version": snapshot.environment_version,
        "timeout_seconds": min(item["timeout_seconds"], row.inputs["timeout"]),
    }
    return entry, {"reviewer": review.actor, "reviewed_at": review.created_at.isoformat()}


def validate_task(session, task, *, lock=False):
    row, snapshot, payload = resolve(session, task.project_id, task.payload["collection_id"],
                                     task.environment_id, task.payload["digest"], lock=lock)
    if snapshot.id != task.environment_snapshot_id or task.payload["timeout_seconds"] > row.inputs["timeout"]:
        raise Conflict("Collection task no longer matches the frozen version")
    return payload
