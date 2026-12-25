"""Use a configured enterprise model with per-project quota and usage attribution."""

from datetime import timedelta
from functools import lru_cache
from re import fullmatch
from time import monotonic
from typing import Annotated, Literal

from fastapi import APIRouter, Header
from pydantic import Field, StringConstraints, TypeAdapter, ValidationError
from sqlalchemy import func, select

from app import model_config, model_costs, services
from app.api.v1 import Db
from app.core.config import get_settings
from app.core.errors import Conflict, NotFound, ValidationFailed
from app.core.ids import new_id
from app.core.logging import request_id_var
from app.db import utcnow
from app.flow_compile import canonical, sha256
from app.flow_contract import StrictModel
from app.models import ModelInvocation, ProjectModelConfig
from app.security.access import actor
from app.security.content import has_credential, model_text
from app.security.upstream import UpstreamError, endpoint, json_request

router = APIRouter(prefix="/model-executions")


class Target(StrictModel):
    kind: Literal["gateway", "local"]
    base_url: str
    model: str = Field(min_length=1, max_length=120)
    credential_ref: str | None = None
    protocol: Literal["standard", "deepseek"] = "standard"
    rate: model_costs.Rate | None = None

    @property
    def is_deepseek(self):
        from urllib.parse import urlsplit

        return self.protocol == "deepseek" or urlsplit(self.base_url).hostname == "api.deepseek.com"


class Routing(StrictModel):
    allow_redacted_egress: bool = Field(default=False, strict=True)
    primary: Target
    fallback: Target | None = None
    daily_requests: int = Field(ge=1, le=10_000)


class Call(StrictModel):
    project_id: str = Field(min_length=1, max_length=32)
    task_id: str = Field(min_length=1, max_length=32)
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    data_level: Literal["L0", "L1", "L2", "L3"]
    approve_redacted_egress: bool = Field(default=False, strict=True)
    confirm_model_call: Literal[True]


def permitted_targets(body: Call, config: Routing):
    for target in (config.primary, config.fallback):
        if target is None:
            continue
        if body.data_level == "L0":
            yield target
        elif body.data_level == "L1" and config.allow_redacted_egress and body.approve_redacted_egress:
            yield target
        elif body.data_level in {"L1", "L2"} and target.kind == "local":
            if endpoint(target.base_url).hostname in {"127.0.0.1", "::1"}:
                yield target


@lru_cache(maxsize=8)
def routing(raw):
    return TypeAdapter(dict[str, Routing]).validate_json(raw or "{}")


def secret(ref):
    if ref is None:
        return None
    if ref.startswith("env:"):
        credential = model_config.credential(ref)
        if credential is None:
            raise UpstreamError("Configured model credential is unavailable")
        return credential.get_secret_value()
    match = fullmatch(r"vault:([a-zA-Z0-9_-]+)/([a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*)#([a-zA-Z0-9_-]+)", ref)
    if not match:
        raise UpstreamError("Invalid model credential reference")
    mount, path, field = match.groups()
    settings = get_settings()
    if not settings.vault_url or not settings.vault_token.get_secret_value():
        raise UpstreamError("Vault is unavailable")
    endpoint(settings.vault_url)
    data = json_request(
        "GET", settings.vault_url.rstrip("/") + f"/v1/{mount}/data/{path}",
        headers={"X-Vault-Token": settings.vault_token.get_secret_value()},
    )
    value = data["data"]["data"][field]
    if not isinstance(value, str) or not value or not all(33 <= ord(char) <= 126 for char in value):
        raise UpstreamError("Configured model credential is invalid")
    return value


def execute_target(target, text):
    endpoint(target.base_url)
    credential = secret(target.credential_ref)
    deepseek = target.is_deepseek
    payload = {"model": target.model, "messages": [{"role": "user", "content": text}], "stream": False}
    if deepseek:
        payload.update(max_tokens=256, thinking={"type": "disabled"})
    else:
        payload["max_completion_tokens"] = 256
    result = json_request("POST", target.base_url.rstrip("/") + "/chat/completions", headers=(
        {"Authorization": f"Bearer {credential}"} if credential is not None else {}
    ), json=payload)
    answer = result["choices"][0]["message"]["content"]
    usage = result["usage"]
    if not isinstance(answer, str) or not answer.strip() or has_credential(answer):
        raise UpstreamError("Invalid model completion")
    if not isinstance(usage, dict):
        raise UpstreamError("Missing usage")
    total = usage["prompt_tokens"]
    details = usage.get("prompt_tokens_details")
    if details is not None and not isinstance(details, dict):
        raise UpstreamError("Invalid prompt token details")
    cached = (details or {}).get("cached_tokens", 0)
    if deepseek:
        cached = usage["prompt_cache_hit_tokens"]
        miss = usage["prompt_cache_miss_tokens"]
        output = usage["completion_tokens"]
        if (any(type(v) is not int or v < 0 for v in (cached, miss, total, output, usage["total_tokens"]))
                or cached + miss != total or total + output != usage["total_tokens"]
                or (details or {}).get("cached_tokens", cached) != cached):
            raise UpstreamError("Inconsistent DeepSeek usage")
    if type(total) is not int or type(cached) is not int or not 0 <= cached <= total <= 100_000_000:
        raise UpstreamError("Invalid prompt token counts")
    provider_id = result.get("id")
    provider_digest = sha256(provider_id) if isinstance(provider_id, str) and provider_id else None
    return answer, total, cached, usage["completion_tokens"], provider_digest


def audit_denial(session, body):
    services.get_task(session, body.task_id, project_id=body.project_id)
    services.audit(session, actor=actor(), action="model.denied", project_id=body.project_id,
                   request_id=request_id_var.get(), resource_type="task", resource_ref=body.task_id)
    session.commit()


@router.post("")
def invoke(
    session: Db, body: Call,
    request_key: Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_.-]{8,128}$")],
):
    settings = get_settings()
    if settings.access_mode != "enterprise":
        raise ValidationFailed("Enterprise mode is required for configured model calls")
    try:
        config = routing(settings.model_routes.get_secret_value()).get(body.project_id)
    except ValidationError:
        raise ValidationFailed("Invalid deployment model routes") from None
    if config is None:
        raise NotFound("No enterprise model route is configured for this project")
    try:
        text = model_text(body.text, body.data_level)
    except ValidationFailed:
        audit_denial(session, body)
        raise
    try:
        targets = list(permitted_targets(body, config))
    except ValueError:
        raise ValidationFailed("Invalid deployment model route") from None
    if not targets:
        audit_denial(session, body)
        raise ValidationFailed("No permitted model route for this data level")
    fingerprint = sha256(canonical(body.model_dump()))
    observed = utcnow()
    services.lock_project(session, body.project_id)
    services.get_task(session, body.task_id, project_id=body.project_id)
    existing = session.scalar(select(ModelInvocation).where(
        ModelInvocation.project_id == body.project_id, ModelInvocation.idempotency_key == request_key,
    ))
    if existing is not None:
        if existing.fingerprint != fingerprint:
            raise Conflict("The model request key is already in use")
        # A lost response may still have incurred a charge. Never send it again.
        if existing.result.get("status") == "RUNNING" and observed - existing.created_at > timedelta(minutes=5):
            return {"id": existing.id, **existing.result, "status": "UNKNOWN", "replay": True,
                    "reason": "RECONCILIATION_REQUIRED", "usage_status": "UNCONFIRMED"}
        return {"id": existing.id, **existing.result, "replay": True}
    day_start = observed.replace(hour=0, minute=0, second=0, microsecond=0)
    requests = session.scalar(select(func.count()).select_from(ModelInvocation).where(
        ModelInvocation.project_id == body.project_id, ModelInvocation.created_at >= day_start,
    ))
    if requests >= config.daily_requests:
        raise Conflict("This project's daily model quota was reached")
    configured = session.get(ProjectModelConfig, body.project_id)
    if configured is not None and configured.model != config.primary.model:
        raise Conflict("The enterprise route does not match the project model configuration")
    row = ModelInvocation(
        id=new_id("inv"), project_id=body.project_id, fingerprint=fingerprint,
        idempotency_key=request_key, result={"status": "RUNNING", "task_id": body.task_id},
    )
    session.add(row)
    services.audit(session, actor=actor(), action="model.invoke", project_id=body.project_id,
                   request_id=request_id_var.get(), resource_type="model_invocation", resource_ref=row.id)
    session.commit()

    attempts = []
    verdict = {
        "status": "FAILED", "task_id": body.task_id, "data_level": body.data_level,
        "approved_egress": body.data_level == "L1" and body.approve_redacted_egress and config.allow_redacted_egress,
    }
    answer = None
    started = monotonic()
    for target in targets:
        start = monotonic()
        try:
            answer, input_tokens, cached, output_tokens, provider_digest = execute_target(target, text)
            usage = model_costs.Usage(
                provider=target.kind, model=target.model, reference=row.id, task_id=body.task_id,
                observed_at=observed, uncached_input=input_tokens - cached,
                cached_input=cached,
                output=output_tokens, evidence_sha256=sha256(canonical({
                    "provider": target.kind, "model": target.model, "input": input_tokens, "output": output_tokens,
                    "cached_input": cached, "provider_id_sha256": provider_digest,
                })), rate=target.rate,
            )
        except (KeyError, IndexError, TypeError, ValueError, UpstreamError) as exc:
            reason = exc.reason if isinstance(exc, UpstreamError) else "INVALID_RESPONSE"
            attempts.append({"target": target.kind, "status": "FAILED", "reason": reason,
                             "usage_status": "UNCONFIRMED", "elapsed_ms": round((monotonic()-start)*1000)})
            answer = None
            if target.is_deepseek:
                break
            continue
        attempts.append({"target": target.kind, "status": "SUCCEEDED", "elapsed_ms": round((monotonic()-start)*1000)})
        verdict["status"] = "SUCCEEDED"
        verdict["provider"] = target.kind
        verdict["model"] = target.model
        if provider_digest:
            verdict["provider_id_sha256"] = provider_digest
        verdict["attempts"] = attempts
        row.result = verdict
        recorded = model_costs.record(
            session, body.project_id, usage, actor=actor(), request_id=request_id_var.get(), commit=False,
        )
        row.result = {**verdict, "usage_id": recorded["id"]}
        break
    if answer is None:
        row.result = {**verdict, "attempts": attempts, "usage_status": "UNCONFIRMED"}
        services.audit(session, actor=actor(), action="model.unconfirmed", project_id=body.project_id,
                       request_id=request_id_var.get(), resource_type="model_invocation", resource_ref=row.id)
    row.result = {**row.result, "elapsed_ms": round((monotonic() - started) * 1000)}
    session.commit()
    return {"id": row.id, **row.result, "answer": answer, "replay": False}
