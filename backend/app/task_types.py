"""任务类型注册表与状态机。

当前任务类型：
- `noop_probe`：无业务副作用，用于验证投递、幂等与断线重查，可直接排队执行。
- `api_business_flow_run`：绑定已批准预检的任务使用 Docker Runner。
"""

from dataclasses import dataclass

from app.core.errors import ValidationFailed


@dataclass(frozen=True)
class TaskType:
    name: str
    requires_approval: bool
    has_side_effects: bool
    executable_in_p1_02: bool


TASK_TYPES: dict[str, TaskType] = {
    "noop_probe": TaskType("noop_probe", False, False, True),
    "api_business_flow_run": TaskType("api_business_flow_run", True, True, False),
}

PENDING_REVIEW = "PENDING_REVIEW"
QUEUED = "QUEUED"
RUNNING = "RUNNING"
FINALIZING = "FINALIZING"
SUCCEEDED = "SUCCEEDED"
FAILED = "FAILED"
CANCELLED = "CANCELLED"
TIMEOUT = "TIMEOUT"
REJECTED = "REJECTED"

TERMINAL = frozenset({SUCCEEDED, FAILED, CANCELLED, TIMEOUT, REJECTED})

TRANSITIONS: dict[str, frozenset[str]] = {
    PENDING_REVIEW: frozenset({QUEUED, CANCELLED, REJECTED}),
    QUEUED: frozenset({RUNNING, CANCELLED, TIMEOUT}),
    RUNNING: frozenset({FINALIZING, CANCELLED, TIMEOUT, FAILED}),
    FINALIZING: frozenset({SUCCEEDED, FAILED, CANCELLED, TIMEOUT}),
}


def resolve(task_type: str) -> TaskType:
    try:
        return TASK_TYPES[task_type]
    except KeyError:
        raise ValidationFailed(
            "task_type is not available in this work package",
            task_type=task_type,
            available=sorted(TASK_TYPES),
        ) from None


def can_transition(current: str, target: str) -> bool:
    return target in TRANSITIONS.get(current, frozenset())
