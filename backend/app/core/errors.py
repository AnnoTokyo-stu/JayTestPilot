"""统一错误码与结构化错误体。"""

from typing import Any


class DomainError(Exception):
    """领域错误。code 是冻结的错误码，status 是对应 HTTP 状态。"""

    code = "INTERNAL_ERROR"
    status = 500

    def __init__(self, message: str, **details: Any) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class ValidationFailed(DomainError):
    code = "VALIDATION_ERROR"
    status = 400


class NotFound(DomainError):
    code = "NOT_FOUND"
    status = 404


class AuthenticationRequired(DomainError):
    code = "AUTHENTICATION_REQUIRED"
    status = 401


class PermissionDenied(DomainError):
    code = "PERMISSION_DENIED"
    status = 403


class ProjectScopeMismatch(DomainError):
    code = "PROJECT_SCOPE_MISMATCH"
    status = 403


class TargetNotAuthorized(DomainError):
    code = "TARGET_NOT_AUTHORIZED"
    status = 403


class DynamicActionsNotAuthorized(DomainError):
    code = "DYNAMIC_ACTIONS_NOT_AUTHORIZED"
    status = 403


class EnvironmentDisabled(DomainError):
    code = "ENVIRONMENT_DISABLED"
    status = 409


class IdempotencyConflict(DomainError):
    code = "IDEMPOTENCY_CONFLICT"
    status = 409


class Conflict(DomainError):
    code = "CONFLICT"
    status = 409


class ApprovalRequired(DomainError):
    code = "APPROVAL_REQUIRED"
    status = 409


ERROR_CODES = (
    "VALIDATION_ERROR",
    "NOT_FOUND",
    "AUTHENTICATION_REQUIRED",
    "PERMISSION_DENIED",
    "PROJECT_SCOPE_MISMATCH",
    "TARGET_NOT_AUTHORIZED",
    "DYNAMIC_ACTIONS_NOT_AUTHORIZED",
    "ENVIRONMENT_DISABLED",
    "IDEMPOTENCY_CONFLICT",
    "CONFLICT",
    "APPROVAL_REQUIRED",
    "INTERNAL_ERROR",
)


def error_body(code: str, message: str, request_id: str | None, details: dict[str, Any]) -> dict:
    return {"error": {"code": code, "message": message, "request_id": request_id, "details": details}}
