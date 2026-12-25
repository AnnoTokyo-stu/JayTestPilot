"""Project-scoped imports, scoring and comparisons for Agent Evaluation."""

from collections import defaultdict
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app import prd, services
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.ids import new_id
from app.evaluation_rules import question_bank
from app.flow_compile import canonical, sha256
from app.models import AgentEvaluation, ExecutionRun

Code = Annotated[str, Field(min_length=1, max_length=110)]
Hash = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Observed = bool | int | Code | None


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: Code
    observations: dict[Code, Observed] = Field(max_length=32)
    proof: dict[Code, Hash] = Field(default_factory=dict, max_length=10)
    run_id: Annotated[str, Field(pattern=r"^run_[a-f0-9]{24}$")] | None = None
    source_project_id: Annotated[str, Field(pattern=r"^proj_[a-f0-9]{24}$")] | None = None
    elapsed_seconds: float | None = Field(default=None, ge=0, le=3600)


class Import(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    dataset: Literal["phase2-v1", "phase2-evaluation-v1"]
    rule_version: Literal["agent-eval-1"]
    session: Code
    revision: Code
    environment: Literal["phase2-local-synthetic"]
    harness: Code | None = None
    model: Code | None = None
    prompt_version: Code | None = None
    samples: list[Sample] = Field(max_length=32)


def _same(actual, expected):
    return type(actual) is type(expected) and actual == expected


def score(body):
    bank = question_bank(body.dataset)
    samples = {}
    for item in body.samples:
        if item.key in samples or item.key not in bank:
            raise ValidationFailed("样本编号重复或不在固定题库内", sample=item.key)
        if item.observations.keys() - bank[item.key][2].keys():
            raise ValidationFailed("样本含未知观测字段", sample=item.key)
        if bool(item.run_id) != bool(item.source_project_id):
            raise ValidationFailed("运行引用需要同时提供运行 ID 和项目 ID", sample=item.key)
        samples[item.key] = item

    metrics = defaultdict(list)
    repeats = defaultdict(list)
    rows = []
    gate_failed = False
    for key, (title, group, criteria) in bank.items():
        item = samples.get(key)
        checks = []
        for code, criterion in criteria.items():
            actual = item.observations.get(code) if item else None
            if code == "evidence" and actual is True and not item.proof:
                actual = False
            passed = _same(actual, criterion.expected)
            checks.append({"key": code, "label": criterion.label, "actual": actual,
                           "expected": criterion.expected, "passed": passed})
            if criterion.metric:
                metrics[criterion.metric].append(passed)
            if criterion.gate and not passed:
                gate_failed = True
        complete = all(check["actual"] is not None for check in checks)
        passed = all(check["passed"] for check in checks)
        if group in {"order", "cart", "password", "cart_failure"}:
            repeats[group].append(tuple(c["actual"] for c in checks) if complete else None)
            if key.endswith(".1"):
                metrics["first_attempt"].append(passed)
        rows.append({
            "key": key, "title": title, "passed": passed, "checks": checks,
            "proof": item.proof if item else {}, "run_id": item.run_id if item else None,
            "source_project_id": item.source_project_id if item else None,
            "elapsed_seconds": item.elapsed_seconds if item else None,
        })
    metrics["stability"] = [
        values[0] is not None and len(set(values)) == 1 for values in repeats.values()
    ]
    metrics["task"] = [row["passed"] for row in rows]
    durations = [row["elapsed_seconds"] for row in rows if row["elapsed_seconds"] is not None]
    return {
        "rows": rows, "gate_failed": gate_failed,
        "metrics": {name: {"passed": sum(flags), "total": len(flags)}
                    for name, flags in metrics.items()},
        "latency_seconds": round(sum(durations) / len(durations), 3) if durations else None,
        "latency_samples": len(durations), "cost": None,
    }


def _summary(record):
    return {
        "id": record.id, "digest": record.digest, "created_at": record.created_at,
        **record.metadata_json, "task": record.result["metrics"]["task"],
        "gate_failed": record.result["gate_failed"],
    }


def import_round(session, project_id, body, *, actor, request_id):
    services.lock_project(session, project_id)
    payload = body.model_dump()
    payload["samples"].sort(key=lambda item: item["key"])
    digest = sha256(canonical(payload))
    existing = session.scalar(select(AgentEvaluation).where(
        AgentEvaluation.project_id == project_id, AgentEvaluation.digest == digest,
    ))
    if existing:
        return _summary(existing)
    result = score(body)
    record = AgentEvaluation(
        id=new_id("eval"), project_id=project_id, digest=digest,
        metadata_json=body.model_dump(exclude={"samples"}), result=result,
    )
    session.add(record)
    prd._audit(session, actor, request_id, project_id, "agent_evaluation.import", record.id,
               dataset=body.dataset, digest=digest)
    session.commit()
    return _summary(record)


def _get(session, project_id, evaluation_id):
    record = session.scalar(select(AgentEvaluation).where(
        AgentEvaluation.id == evaluation_id, AgentEvaluation.project_id == project_id,
    ))
    if record is None:
        raise NotFound("找不到该项目的评测记录")
    return record


def list_rounds(session, project_id, page):
    services.get_project(session, project_id)
    records = list(session.scalars(select(AgentEvaluation).where(
        AgentEvaluation.project_id == project_id,
    ).order_by(AgentEvaluation.created_at.desc(), AgentEvaluation.id.desc())
        .offset((page - 1) * 25).limit(26)))
    return {"items": [_summary(record) for record in records[:25]], "has_more": len(records) > 25}


def detail(session, project_id, evaluation_id, baseline_id=None):
    from app import model_costs

    record = _get(session, project_id, evaluation_id)
    rows = record.result["rows"]
    run_ids = {row["run_id"] for row in rows if row["run_id"]}
    sources = dict(session.execute(
        select(ExecutionRun.id, ExecutionRun.project_id).where(ExecutionRun.id.in_(run_ids))
    ).all()) if run_ids else {}
    result = {**_summary(record), **record.result, "cost": model_costs.for_evaluation(session, project_id, evaluation_id), "rows": [
        {**row, "source_available": bool(row["run_id"] and sources.get(row["run_id"]) == row["source_project_id"])}
        for row in rows
    ]}
    if baseline_id is None:
        return result
    base = _get(session, project_id, baseline_id)
    if (base.id == record.id or base.metadata_json["environment"] != record.metadata_json["environment"]
        or base.metadata_json["rule_version"] != record.metadata_json["rule_version"]):
        raise Conflict("请选择同一环境和判分规则下的另一轮评测")
    changes = compare_rows(record.result["rows"], base.result["rows"])
    return {**result, "comparison": {
        "baseline": _summary(base), "changes": changes,
        "comparable": sum(value != "NEW" for value in changes.values()),
    }}


def compare_rows(rows, baseline_rows):
    previous = {row["key"]: row for row in baseline_rows}
    changes = {}
    for row in rows:
        old = previous.get(row["key"])
        if old is None:
            change = "NEW"
        elif old["passed"] == row["passed"]:
            change = "UNCHANGED"
        else:
            change = "IMPROVED" if row["passed"] else "REGRESSED"
        changes[row["key"]] = change
    return changes


def sample_evidence(session, project_id, evaluation_id, sample_key):
    record = _get(session, project_id, evaluation_id)
    row = next((item for item in record.result["rows"] if item["key"] == sample_key), None)
    if row is None:
        raise NotFound("找不到该评测样本")
    return {"evaluation_id": record.id, "digest": record.digest, **row}
