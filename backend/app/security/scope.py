"""项目归属与目标授权校验。后端始终重新校验，不依赖调用方。"""

from urllib.parse import urlparse

from app.core.errors import (
    DynamicActionsNotAuthorized,
    EnvironmentDisabled,
    ProjectScopeMismatch,
    TargetNotAuthorized,
    ValidationFailed,
)
from app.models import Environment


def assert_environment_in_project(environment: Environment, project_id: str) -> None:
    if environment.project_id != project_id:
        raise ProjectScopeMismatch(
            "environment does not belong to the given project",
            project_id=project_id,
            environment_id=environment.id,
        )


def assert_environment_usable(environment: Environment) -> None:
    if not environment.enabled:
        raise EnvironmentDisabled(
            "environment is disabled and cannot accept new tasks", environment_id=environment.id
        )


def host_of(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValidationFailed("target must be an absolute http(s) URL", target=url)
    return parsed.netloc


def assert_targets_allowed(targets: list[str], environment: Environment) -> None:
    allowed = set(environment.allowed_hosts)
    for target in targets:
        if host_of(target) not in allowed:
            raise TargetNotAuthorized(
                "target host is not in the environment allowlist",
                target=target,
                allowed_hosts=sorted(allowed),
            )


def assert_dynamic_actions_allowed(requested: bool, environment: Environment) -> None:
    """动态业务写入默认关闭，环境未放开时拒绝。"""
    if requested and not environment.allow_dynamic_actions:
        raise DynamicActionsNotAuthorized(
            "environment does not authorize dynamic business writes",
            environment_id=environment.id,
        )
