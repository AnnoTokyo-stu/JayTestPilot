"""Secret 引用校验与脱敏。

环境只保存受控引用，形如 `env:NAME` 或 `vault:path#key`。
写入明文会被拒绝，因此 API 响应、日志和快照中不会出现 Secret 明文。
"""

import re
import unicodedata
from typing import Any

from app.core.errors import ValidationFailed

REF_PATTERN = re.compile(r"^(env:[A-Z][A-Z0-9_]{1,63}|vault:[A-Za-z0-9_\-/]{1,120}#[A-Za-z0-9_\-]{1,64})$")

_SENSITIVE_KEY = re.compile(r"(secret|password|passwd|token|api[_-]?key|cookie|authorization)", re.I)
REDACTED = "***"


def is_sensitive_key(key: str) -> bool:
    normalized = unicodedata.normalize("NFKC", key)
    return bool(_SENSITIVE_KEY.search(normalized) or re.search(r"密码|密钥|令牌", normalized))


def validate_secret_refs(secret_refs: dict[str, Any]) -> dict[str, str]:
    """只接受受控引用。任何不符合格式的值视为疑似明文并拒绝。"""
    validated: dict[str, str] = {}
    for name, ref in secret_refs.items():
        if not isinstance(ref, str) or not REF_PATTERN.match(ref):
            raise ValidationFailed(
                "secret_refs only accepts controlled references such as 'env:NAME'",
                secret_name=name,
            )
        validated[name] = ref
    return validated


def reject_plaintext_in_variables(variables: dict[str, Any]) -> dict[str, Any]:
    """普通变量不得承载敏感字段，敏感内容必须走 secret_refs。"""
    for name in variables:
        if is_sensitive_key(name):
            raise ValidationFailed(
                "sensitive values must be declared in secret_refs, not variables",
                variable_name=name,
            )
    return variables


def redact(value: Any) -> Any:
    """按键名脱敏，用于日志与对外投影。"""
    if isinstance(value, dict):
        return {
            k: (REDACTED if is_sensitive_key(str(k)) else redact(v)) for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value
