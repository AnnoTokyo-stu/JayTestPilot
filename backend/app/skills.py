"""Project-owned checklist revisions, review, and recorded applications."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints
from sqlalchemy import select

from app import execution, flow_services, services, skill_examples
from app.core.errors import Conflict, NotFound, TargetNotAuthorized, ValidationFailed
from app.core.ids import new_id
from app.flow_compile import canonical, sha256
from app.flow_contract import StrictModel
from app.models import ApiOperation, KnowledgeSource, SkillUsage, SkillVersion
from app.prd import scoped

Kind = Literal["ORDER_CONSISTENCY", "WEB_DIAGNOSIS", "TEST_DESIGN", "LOCATOR_ANALYSIS", "API_TESTING"]
Visibility = Literal["LOCAL", "PUBLIC"]
Key = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z][a-z0-9-]{1,63}$")]
Id = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
Note = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1200)]
Check = Literal[
    "PAYMENT_REJECTED",
    "ORDER_CANCELLED",
    "NO_PAYMENTS",
    "FAILED_STEP",
    "EVIDENCE_MATCH",
    "SEPARATE_FACTS",
    "REQUIREMENT_TRACE", "EXECUTABLE_STEPS", "EXPECTED_RESULT",
    "SNAPSHOT_PROOF", "UNIQUE_SCOPE", "VERIFIED_CANDIDATE",
    "PINNED_CONTRACT", "HTTP_EXPECTATION", "BUSINESS_ASSERTION",
]

_TEMPLATES = {
    "ORDER_CONSISTENCY": {
        "title": "订单交易一致性",
        "checks": {
            "PAYMENT_REJECTED": "同一订单取消后再次支付，预期 HTTP 409",
            "ORDER_CANCELLED": "支付被拒后，订单状态仍为 CANCELLED",
            "NO_PAYMENTS": "支付被拒后，支付记录为空",
        },
    },
    "WEB_DIAGNOSIS": {
        "title": "Web 失败诊断",
        "checks": {
            "FAILED_STEP": "指出真实失败步骤和原因码",
            "EVIDENCE_MATCH": "引用本次执行已保存的证据 SHA-256",
            "SEPARATE_FACTS": "分别记录已观测事实和待验证原因",
        },
    },
}
_TEMPLATES.update(skill_examples.TEMPLATES)
_ORDER_ACTIONS = {
    ("POST", "/orders/{orderId}/cancel"): "cancel",
    ("POST", "/orders/{orderId}/pay"): "pay",
    ("GET", "/orders/{orderId}"): "order",
    ("GET", "/orders/{orderId}/payments"): "payments",
}


class Create(StrictModel):
    project_id: Id
    key: Key
    title: Title
    kind: Kind
    checks: list[Check] = Field(min_length=1, max_length=3)
    knowledge_id: Id | None = None


class Review(StrictModel):
    action: Literal["PUBLISH", "WITHDRAW"]
    visibility: Visibility = "LOCAL"
    confirm_public: bool = False


class Lookup(StrictModel):
    project_id: Id
    key: Key


class Diagnosis(StrictModel):
    failed_step: Note = ""
    reason_code: Note = ""
    evidence_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    observed_facts: Note = ""
    possible_causes: Note = ""


class Use(StrictModel):
    target_id: Id
    draft_checks: list[Check] | None = Field(default=None, max_length=3)
    diagnosis: Diagnosis | None = None


def templates():
    return [
        {
            "kind": kind,
            "title": info["title"],
            "checks": [{"id": key, "label": value} for key, value in info["checks"].items()],
        }
        for kind, info in _TEMPLATES.items()
    ]


def _group(project_id, key):
    return (SkillVersion.project_id == project_id, SkillVersion.key == key)


def _definition(version):
    return {
        key: getattr(version, key)
        for key in (
            "id",
            "project_id",
            "key",
            "title",
            "kind",
            "revision",
            "checks",
            "knowledge_id",
            "digest",
        )
    }


def version_out(version):
    return {
        **_definition(version),
        "status": version.status,
        "visibility": version.visibility,
        "validation": version.validation,
    }


def _knowledge_ref(session, project_id, knowledge_id, *, cloud=False):
    if not knowledge_id:
        return None
    item = scoped(session.get(KnowledgeSource, knowledge_id), project_id)
    if item.publication_status != "PUBLISHED" or item.index_status != "READY":
        raise Conflict("引用资料必须是当前已发布版")
    if cloud and item.visibility != "PUBLIC":
        raise TargetNotAuthorized("引用资料仅可本地使用")
    return {
        "id": item.id,
        "asset_id": item.asset_id,
        "source": item.source,
        "revision": item.revision,
        "kind": item.kind,
    }


def _audit(session, version, action, *, actor, request_id, **details):
    services.audit(
        session,
        actor=actor,
        request_id=request_id,
        action=f"skill.{action}",
        resource_type="skill_version",
        resource_ref=version.id,
        project_id=version.project_id,
        revision=version.revision,
        **details,
    )


def create(session, body, *, actor, request_id):
    services.lock_project(session, body.project_id)
    known = _TEMPLATES[body.kind]["checks"]
    if len(body.checks) != len(set(body.checks)) or not set(body.checks).issubset(known):
        raise ValidationFailed("检查项必须来自当前模板且每项只能选择一次")
    _knowledge_ref(session, body.project_id, body.knowledge_id)
    latest = session.scalar(
        select(SkillVersion)
        .where(*_group(body.project_id, body.key))
        .order_by(SkillVersion.revision.desc())
        .limit(1)
    )
    if latest and latest.kind != body.kind:
        raise Conflict("同一规则标识必须使用同一种模板")
    fields = body.model_dump()
    fields["checks"] = [key for key in known if key in body.checks]
    version = SkillVersion(
        id=new_id("skv"),
        revision=latest.revision + 1 if latest else 1,
        digest=sha256(canonical(fields)),
        status="DRAFT",
        visibility="LOCAL",
        **fields,
    )
    session.add(version)
    _audit(session, version, "create", actor=actor, request_id=request_id)
    session.commit()
    return version_out(version)


def list_versions(session, project_id, page, size=25):
    services.get_project(session, project_id)
    versions = session.scalars(
        select(SkillVersion)
        .where(SkillVersion.project_id == project_id)
        .order_by(SkillVersion.created_at.desc(), SkillVersion.id)
        .offset((page - 1) * size)
        .limit(size + 1)
    ).all()
    return {
        "items": [version_out(item) for item in versions[:size]],
        "has_more": len(versions) > size,
    }


def _asserts(step, pointer, expected):
    return any(a["pointer"] == pointer and a["equals"] == expected for a in step["assertions"])


def _order_checks(steps):
    cancelled = set()
    rejected = set()
    states = set()
    payments = set()
    for step in steps:
        binding = step["inputs"].get("path.orderId")
        if not binding:
            continue
        if binding["source"] == "step":
            order = ("step", binding["step"], binding["pointer"])
        elif binding["source"] == "literal" and isinstance(binding["value"], str | int):
            order = ("literal", canonical(binding["value"]))
        elif binding["source"] in {"fixture", "environment"}:
            order = (binding["source"], binding["name"])
        else:
            continue
        action = step["action"]
        status = step["expected_status"]
        if action == "cancel" and 200 <= status < 300:
            cancelled.add(order)
        elif action == "pay" and status == 409 and order in cancelled:
            rejected.add(order)
        elif (
            action == "order"
            and status == 200
            and order in rejected
            and _asserts(step, "/status", "CANCELLED")
        ):
            states.add(order)
        elif (
            action == "payments" and status == 200 and order in rejected and _asserts(step, "", [])
        ):
            payments.add(order)
    return {
        "PAYMENT_REJECTED": bool(rejected),
        "ORDER_CANCELLED": bool(states),
        "NO_PAYMENTS": bool(payments & states) if states else bool(payments),
    }


def _diagnosis_checks(run, diagnosis):
    failed = next((step for step in run["steps"] if step["status"] == "FAILED"), None)
    evidence = run["evidence"]
    return {
        "FAILED_STEP": bool(
            failed
            and diagnosis.failed_step == failed["key"]
            and diagnosis.reason_code
            and diagnosis.reason_code == run["reason_code"]
        ),
        "EVIDENCE_MATCH": bool(
            evidence
            and run["evidence_status"] == "COMPLETE"
            and diagnosis.evidence_sha256 == evidence["sha256"]
        ),
        "SEPARATE_FACTS": bool(
            diagnosis.observed_facts
            and diagnosis.possible_causes
            and diagnosis.observed_facts != diagnosis.possible_causes
        ),
    }


def _assessment(version, observed):
    result = [
        {
            "id": check,
            "label": _TEMPLATES[version.kind]["checks"][check],
            "passed": bool(observed.get(check)),
        }
        for check in version.checks
    ]
    return {"passed": all(check["passed"] for check in result), "checks": result}


def _validation_cases(kind):
    if kind in skill_examples.TEMPLATES:
        checks = skill_examples.TEMPLATES[kind]["checks"]
        return [("完整检查", True, dict.fromkeys(checks, True)), *[
            ("缺少 " + label, False, {key: key != omitted for key in checks})
            for omitted, label in checks.items()
        ]]
    if kind == "ORDER_CONSISTENCY":
        inputs = {"path.orderId": {"source": "step", "step": "created", "pointer": "/id"}}
        steps = [
            {"action": "cancel", "expected_status": 200, "assertions": [], "inputs": inputs},
            {"action": "pay", "expected_status": 409, "assertions": [], "inputs": inputs},
            {
                "action": "order",
                "expected_status": 200,
                "assertions": [{"pointer": "/status", "equals": "CANCELLED"}],
                "inputs": inputs,
            },
            {
                "action": "payments",
                "expected_status": 200,
                "assertions": [{"pointer": "", "equals": []}],
                "inputs": inputs,
            },
        ]
        return [
            ("完整订单检查", True, _order_checks(steps)),
            ("缺少拒绝支付检查", False, _order_checks(steps[:1] + steps[2:])),
            ("缺少订单状态检查", False, _order_checks(steps[:2] + steps[3:])),
            ("只验拒付与订单状态，漏查支付记录", False, _order_checks(steps[:3])),
        ]
    digest = "1" * 64
    run = {
        "steps": [{"key": "cart", "status": "FAILED"}],
        "reason_code": "UI_ASSERTION_FAILED",
        "evidence_status": "COMPLETE",
        "evidence": {"sha256": digest},
    }
    candidate = Diagnosis(
        failed_step="cart",
        reason_code="UI_ASSERTION_FAILED",
        evidence_sha256=digest,
        observed_facts="购物车断言失败",
        possible_causes="待核对用例数量",
    )
    return [
        ("完整诊断", True, _diagnosis_checks(run, candidate)),
        (
            "步骤与真实失败不符",
            False,
            _diagnosis_checks(run, candidate.model_copy(update={"failed_step": "login"})),
        ),
        (
            "有诊断原因，缺少证据",
            False,
            _diagnosis_checks(run, candidate.model_copy(update={"evidence_sha256": None})),
        ),
        (
            "缺少待验证原因",
            False,
            _diagnosis_checks(run, candidate.model_copy(update={"possible_causes": ""})),
        ),
    ]


def validate(session, project_id, version_id, *, actor, request_id):
    services.lock_project(session, project_id)
    version = scoped(session.get(SkillVersion, version_id), project_id)
    if version.status != "DRAFT":
        raise Conflict("仅草稿可以重新验证")
    _knowledge_ref(session, project_id, version.knowledge_id)
    cases = []
    for name, expected, observed in _validation_cases(version.kind):
        result = _assessment(version, observed)
        cases.append(
            {
                "name": name,
                "expected": expected,
                "actual": result["passed"],
                "passed": result["passed"] == expected,
                "checks": result["checks"],
            }
        )
    missing = [key for key in _TEMPLATES[version.kind]["checks"] if key not in version.checks]
    version.validation = {
        "passed": not missing and all(case["passed"] for case in cases),
        "missing": missing,
        "cases": cases,
        "rules_digest": version.digest,
    }
    _audit(
        session,
        version,
        "validate",
        actor=actor,
        request_id=request_id,
        passed=version.validation["passed"],
    )
    session.commit()
    return version_out(version)


def review(session, project_id, version_id, body, *, actor, request_id):
    services.lock_project(session, project_id)
    version = scoped(session.get(SkillVersion, version_id), project_id)
    if body.action == "WITHDRAW":
        if version.status == "WITHDRAWN":
            return version_out(version)
        if version.status != "PUBLISHED":
            raise Conflict("仅当前已发布版本可以撤回")
        version.status = "WITHDRAWN"
        version.visibility = "LOCAL"
    else:
        if version.status != "DRAFT" or not (version.validation or {}).get("passed"):
            raise Conflict("仅验证通过的草稿可以发布")
        if body.visibility == "PUBLIC" and not body.confirm_public:
            raise ValidationFailed("发布给 Harness 前必须人工确认可公开")
        _knowledge_ref(session, project_id, version.knowledge_id, cloud=body.visibility == "PUBLIC")
        versions = session.scalars(
            select(SkillVersion).where(
                *_group(project_id, version.key),
                SkillVersion.id != version.id,
                SkillVersion.status.in_(("PUBLISHED", "SUPERSEDED", "WITHDRAWN")),
            )
        ).all()
        if any(item.revision > version.revision for item in versions):
            raise Conflict("不能发布早于已处理版本的草稿")
        for item in versions:
            if item.status == "PUBLISHED":
                item.status = "SUPERSEDED"
                item.visibility = "LOCAL"
        version.status = "PUBLISHED"
        version.visibility = body.visibility
    _audit(session, version, body.action.lower(), actor=actor, request_id=request_id)
    session.commit()
    return version_out(version)


def lookup_public(session, body):
    services.get_project(session, body.project_id)
    version = session.scalar(
        select(SkillVersion).where(
            *_group(body.project_id, body.key),
            SkillVersion.status == "PUBLISHED",
        )
    )
    if version is None or version.visibility != "PUBLIC":
        raise NotFound("未找到可提供给 Harness 的当前规则")
    source = _knowledge_ref(session, body.project_id, version.knowledge_id, cloud=True)
    return {
        **_definition(version),
        "checks": [
            {"id": check, "instruction": _TEMPLATES[version.kind]["checks"][check]}
            for check in version.checks
        ],
        "knowledge": source,
    }


def _order_application(session, project_id, body):
    flow = flow_services.get_flow(session, project_id, body.target_id)
    operations = {
        row.id: _ORDER_ACTIONS.get((row.method.upper(), row.path))
        for row in session.scalars(
            select(ApiOperation).where(
                ApiOperation.project_id == project_id,
                ApiOperation.id.in_([step["operation_id"] for step in flow.steps]),
            )
        )
    }
    observed = _order_checks(
        [{**step, "action": operations.get(step["operation_id"])} for step in flow.steps]
    )
    if body.draft_checks is not None:
        observed = {
            check: passed and check in body.draft_checks for check, passed in observed.items()
        }
    return observed


def _usage_out(usage):
    return {
        key: getattr(usage, key)
        for key in (
            "id",
            "skill_version_id",
            "target_id",
            "target_kind",
            "result",
            "diagnosis",
            "created_at",
        )
    }


def apply(session, project_id, version_id, body, *, actor, request_id):
    services.lock_project(session, project_id)
    version = scoped(session.get(SkillVersion, version_id), project_id)
    binding = {"version_id": version_id, **body.model_dump()}
    evidence = None
    if expanded := skill_examples.APPLICATIONS.get(version.kind):
        if body.diagnosis is not None:
            raise ValidationFailed("该模板使用项目证据和检查项")
        target_kind, observed, evidence = expanded(session, project_id, body.target_id)
        if body.draft_checks is not None:
            if set(body.draft_checks) - set(version.checks):
                raise ValidationFailed("试用检查项必须属于当前规则")
            observed = {key: passed and key in body.draft_checks for key, passed in observed.items()}
        binding.update(evidence=evidence, observed=observed)
    digest = sha256(canonical(binding))
    existing = session.scalar(
        select(SkillUsage).where(SkillUsage.project_id == project_id, SkillUsage.digest == digest)
    )
    if existing:
        return _usage_out(existing)
    if version.status != "PUBLISHED":
        raise Conflict("仅当前已发布版本可新增试用记录")
    _knowledge_ref(session, project_id, version.knowledge_id)
    diagnosis = None
    if version.kind == "ORDER_CONSISTENCY":
        target_kind = "FLOW"
        if body.diagnosis is not None:
            raise ValidationFailed("订单规则使用业务流版本和检查项")
        observed = _order_application(session, project_id, body)
    elif version.kind == "WEB_DIAGNOSIS":
        target_kind = "WEB_RUN"
        if body.draft_checks is not None:
            raise ValidationFailed("Web 诊断规则使用失败运行和诊断草稿")
        run = execution.get_result(session, project_id, body.target_id)
        if not run.get("web_artifact_id") or run["status"] != "FAILED":
            raise ValidationFailed("请选择一次失败的 Web 执行")
        candidate = body.diagnosis or Diagnosis()
        observed = _diagnosis_checks(run, candidate)
        diagnosis = candidate.model_dump()
    result = _assessment(version, observed)
    if evidence is not None:
        result["evidence"] = evidence
    usage = SkillUsage(
        id=new_id("sku"),
        project_id=project_id,
        skill_version_id=version_id,
        target_id=body.target_id,
        target_kind=target_kind,
        digest=digest,
        result=result,
        diagnosis=diagnosis,
    )
    session.add(usage)
    _audit(
        session,
        version,
        "apply",
        actor=actor,
        request_id=request_id,
        usage_id=usage.id,
        target_id=body.target_id,
    )
    session.commit()
    return _usage_out(usage)


def detail(session, project_id, version_id, page, size=20):
    version = scoped(session.get(SkillVersion, version_id), project_id)
    usages = session.scalars(
        select(SkillUsage)
        .where(SkillUsage.project_id == project_id, SkillUsage.skill_version_id == version.id)
        .order_by(SkillUsage.created_at.desc(), SkillUsage.id)
        .offset((page - 1) * size)
        .limit(size + 1)
    ).all()
    return {
        **version_out(version),
        "usages": [_usage_out(item) for item in usages[:size]],
        "has_more": len(usages) > size,
    }
