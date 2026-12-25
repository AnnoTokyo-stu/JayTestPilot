"""Content checks shared by model transport and local projections."""

import re
import unicodedata

from app.core.errors import ValidationFailed
from app.security.secrets import REF_PATTERN, is_sensitive_key

_CREDENTIAL = re.compile(
    r"""(?ix)(?:\b(?:password|passwd|token|secret|api[_-]?key|cookie|authorization|"""
    r"""access[_-]?token|refresh[_-]?token|client[_-]?secret|密码|密钥|令牌)["']?\s*[:=]"""
    r"""|\bbearer\s+\S+|-----BEGIN [^-\n]*PRIVATE KEY-----|\bsk-[\w-]{12,})"""
)
_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}")
_PHONE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")


def has_credential(text: str) -> bool:
    return bool(_CREDENTIAL.search(unicodedata.normalize("NFKC", text)))


def model_text(text: str, level: str) -> str:
    if level not in {"L0", "L1", "L2"} or has_credential(text):
        raise ValidationFailed("Content is not eligible for model processing")
    if level == "L1":
        return _PHONE.sub("[phone]", _EMAIL.sub("[email]", unicodedata.normalize("NFKC", text)))
    return text


def safe_output(value):
    """Do not emit free text containing credential assignments."""
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            if not isinstance(key, str) or has_credential(key):
                continue
            if key == "secret_refs" and isinstance(item, dict):
                result[key] = {name: ref for name, ref in item.items()
                               if isinstance(ref, str) and REF_PATTERN.fullmatch(ref)
                               and isinstance(name, str) and not has_credential(name)}
            else:
                result[key] = "***" if is_sensitive_key(key) else safe_output(item)
        return result
    if isinstance(value, (tuple, list)):
        return [safe_output(item) for item in value]
    if isinstance(value, str) and has_credential(value):
        return "***"
    return value
