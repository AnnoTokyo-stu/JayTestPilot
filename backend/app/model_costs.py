"""Project model usage and reconciliation. Transport usage alone never implies a charge."""

from collections import defaultdict
from datetime import UTC
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, StringConstraints
from sqlalchemy import select

from app import services
from app.core.errors import Conflict, ValidationFailed
from app.core.ids import new_id
from app.flow_compile import canonical, sha256
from app.flow_contract import StrictModel
from app.models import AgentEvaluation, AgentTask, ModelCall
from app.prd import scoped

Ref = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9_.:/-]{1,180}$")]
Id = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
Currency = Annotated[str, StringConstraints(pattern=r"^[A-Z]{3}$")]
Money = Annotated[Decimal, Field(ge=0, max_digits=18, decimal_places=8)]
Tokens = Annotated[int, Field(strict=True, ge=0, le=100_000_000)]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class Rate(StrictModel):
    currency: Currency
    uncached_per_million: Money
    cached_per_million: Money
    cache_write_per_million: Money = Decimal(0)
    output_per_million: Money
    source: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]


class Usage(StrictModel):
    provider: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.-]{1,64}$")]
    model: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_./:-]{1,120}$")]
    reference: Ref
    observed_at: AwareDatetime
    task_id: Id | None = None
    evaluation_id: Id | None = None
    sample_key: Annotated[str, StringConstraints(min_length=1, max_length=110)] | None = None
    uncached_input: Tokens
    cached_input: Tokens
    cache_write: Tokens = 0
    output: Tokens
    evidence_sha256: Digest
    rate: Rate | None = None


class Bill(StrictModel):
    currency: Currency
    amount: Money
    receipt_line: Ref
    evidence_sha256: Digest
    kind: Literal["PROVIDER", "FIXTURE"]
    confirmed: Literal[True]


def _money(value):
    return format(value.quantize(Decimal("0.00000001"), rounding=ROUND_HALF_UP), "f")


def _estimate(body):
    rate = body.rate
    if rate is None:
        return None
    cost = (
        body.uncached_input * rate.uncached_per_million
        + body.cached_input * rate.cached_per_million
        + body.cache_write * rate.cache_write_per_million
        + body.output * rate.output_per_million
    )
    return {
        "amount": _money(cost / 1_000_000),
        "currency": rate.currency,
        "rate": rate.model_dump(mode="json"),
    }


def _out(row):
    return {
        key: getattr(row, key)
        for key in (
            "id",
            "task_id",
            "evaluation_id",
            "sample_key",
            "provider",
            "model",
            "reference",
            "observed_at",
            "usage",
            "estimate",
            "bill",
        )
    }


def _audit(session, row, action, actor, request_id):
    services.audit(
        session,
        actor=actor,
        action="model_cost." + action,
        resource_type="model_call",
        resource_ref=row.id,
        project_id=row.project_id,
        request_id=request_id,
    )


def record(session, project_id, body, *, actor, request_id, commit=True):
    services.lock_project(session, project_id)
    if not body.task_id and not body.evaluation_id:
        raise ValidationFailed("请关联任务或评测")
    if body.task_id:
        scoped(session.get(AgentTask, body.task_id), project_id)
    if body.evaluation_id:
        evaluation = scoped(session.get(AgentEvaluation, body.evaluation_id), project_id)
        if body.sample_key not in {row["key"] for row in evaluation.result["rows"]}:
            raise ValidationFailed("请关联该评测中的样本编号")
    elif body.sample_key:
        raise ValidationFailed("样本编号需要关联评测")
    payload = body.model_copy(update={"observed_at": body.observed_at.astimezone(UTC)}).model_dump(
        mode="json"
    )
    digest = sha256(canonical(payload))
    existing = session.scalar(
        select(ModelCall).where(
            ModelCall.project_id == project_id,
            ModelCall.provider == body.provider,
            ModelCall.reference == body.reference,
        )
    )
    if existing:
        if existing.digest != digest:
            raise Conflict("该服务方调用编号已关联另一份用量记录")
        return _out(existing)
    row = ModelCall(
        id=new_id("mdl"),
        project_id=project_id,
        provider=body.provider,
        model=body.model,
        reference=body.reference,
        observed_at=body.observed_at,
        digest=digest,
        task_id=body.task_id,
        evaluation_id=body.evaluation_id,
        sample_key=body.sample_key,
        usage={
            key: payload[key]
            for key in (
                "uncached_input",
                "cached_input",
                "cache_write",
                "output",
                "evidence_sha256",
            )
        },
        estimate=_estimate(body),
    )
    session.add(row)
    _audit(session, row, "record", actor, request_id)
    if commit:
        session.commit()
    else:
        session.flush()
    return _out(row)


def reconcile(session, project_id, call_id, body, *, actor, request_id):
    services.lock_project(session, project_id)
    row = scoped(session.get(ModelCall, call_id), project_id)
    bill = {**body.model_dump(mode="json"), "amount": _money(body.amount)}
    if row.bill:
        if row.bill == bill:
            return _out(row)
        if row.bill["kind"] != "FIXTURE" or body.kind != "PROVIDER":
            raise Conflict("该调用已有一条核对过的账单")
    existing = session.scalar(
        select(ModelCall.id).where(
            ModelCall.project_id == project_id,
            ModelCall.provider == row.provider,
            ModelCall.receipt_line == body.receipt_line,
            ModelCall.id != row.id,
        )
    )
    if existing:
        raise Conflict("此账单行已用于核对另一条调用")
    row.bill, row.receipt_line = bill, body.receipt_line
    _audit(session, row, "reconcile", actor, request_id)
    session.commit()
    return _out(row)


def list_calls(session, project_id, page):
    services.get_project(session, project_id)
    records = list(
        session.scalars(
            select(ModelCall)
            .where(ModelCall.project_id == project_id)
            .order_by(ModelCall.observed_at.desc(), ModelCall.id.desc())
            .offset((page - 1) * 25)
            .limit(26)
        )
    )
    return {"items": [_out(row) for row in records[:25]], "has_more": len(records) > 25}


def summarize(rows):
    totals = defaultdict(lambda: [Decimal(0), 0])
    uncollected = 0
    for row in rows:
        bill, estimate = row.bill, row.estimate
        if not bill or bill["kind"] != "PROVIDER":
            uncollected += 1
        entries = [("FIXTURE" if bill["kind"] == "FIXTURE" else "BILLED", bill)] if bill else []
        if estimate:
            entries.append(("ESTIMATE", estimate))
        for kind, value in entries:
            total = totals[(kind, value["currency"])]
            total[0] += Decimal(value["amount"])
            total[1] += 1
    return {
        "calls": len(rows),
        "uncollected": uncollected,
        "amounts": [
            {"kind": key[0], "currency": key[1], "amount": _money(value[0]), "calls": value[1]}
            for key, value in sorted(totals.items())
        ],
    }


def for_evaluation(session, project_id, evaluation_id):
    rows = list(
        session.scalars(
            select(ModelCall).where(
                ModelCall.project_id == project_id,
                ModelCall.evaluation_id == evaluation_id,
            )
        )
    )
    if not rows:
        return None
    samples = defaultdict(list)
    for row in rows:
        samples[row.sample_key].append(row)
    return {**summarize(rows), "samples": {key: summarize(items) for key, items in samples.items()}}


def trend(session, project_id, window):
    lower, upper = window.bounds
    rows = list(
        session.scalars(
            select(ModelCall).where(
                ModelCall.project_id == project_id,
                ModelCall.observed_at >= lower,
                ModelCall.observed_at < upper,
            )
        )
    )
    if not rows:
        return None
    days = defaultdict(list)
    for row in rows:
        days[window.bucket(row.observed_at)].append(row)
    return {
        **summarize(rows),
        "periods": [
            {"start": start, "end": end, **summarize(days[start])}
            for start, end in window.periods()
        ],
    }
