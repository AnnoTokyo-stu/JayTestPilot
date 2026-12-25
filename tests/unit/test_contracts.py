"""契约不变量：错误码、任务状态机、幂等指纹与 MCP 只读边界。不需要数据库。"""

from app.core.errors import ERROR_CODES, DomainError, error_body
from app.mcp.tools import READ_ONLY_TOOLS, TOOLS
from app.schemas import TaskCreate
from app.services import fingerprint
from app.task_types import (
    PENDING_REVIEW,
    QUEUED,
    RUNNING,
    SUCCEEDED,
    TASK_TYPES,
    TERMINAL,
    can_transition,
)


def test_error_body_shape_is_frozen():
    body = error_body("NOT_FOUND", "project not found", "req-1", {"project_id": "proj_x"})
    assert set(body) == {"error"}
    assert set(body["error"]) == {"code", "message", "request_id", "details"}
    assert body["error"]["details"]["project_id"] == "proj_x"


def test_every_domain_error_subclass_uses_a_registered_code():
    def subclasses(cls):
        for sub in cls.__subclasses__():
            yield sub
            yield from subclasses(sub)

    for cls in subclasses(DomainError):
        assert cls.code in ERROR_CODES, cls.__name__
        assert 400 <= cls.status < 600


def test_task_state_machine_rejects_illegal_jumps():
    assert can_transition(PENDING_REVIEW, QUEUED)
    assert can_transition(QUEUED, RUNNING)
    assert not can_transition(QUEUED, SUCCEEDED)
    assert not can_transition(PENDING_REVIEW, RUNNING)
    for terminal in TERMINAL:
        assert not can_transition(terminal, QUEUED)


def test_task_type_registry_marks_side_effects_and_approval():
    assert TASK_TYPES["noop_probe"].has_side_effects is False
    assert TASK_TYPES["noop_probe"].requires_approval is False
    assert TASK_TYPES["noop_probe"].executable_in_p1_02 is True
    assert TASK_TYPES["api_business_flow_run"].has_side_effects is True
    assert TASK_TYPES["api_business_flow_run"].requires_approval is True
    # 本期没有执行器，不允许声称可执行。
    assert TASK_TYPES["api_business_flow_run"].executable_in_p1_02 is False


def test_fingerprint_is_order_independent_but_content_sensitive():
    base = {"project_id": "p", "environment_id": "e", "task_type": "noop_probe"}
    one = TaskCreate(**base, payload={"a": 1, "b": [1, 2]})
    reordered = TaskCreate(**base, payload={"b": [1, 2], "a": 1})
    different = TaskCreate(**base, payload={"a": 1, "b": [2, 1]})

    assert fingerprint(one) == fingerprint(reordered)
    assert fingerprint(one) != fingerprint(different)


def test_mcp_writes_are_limited_to_preparation_and_approved_plan_launch():
    assert set(TOOLS) - set(READ_ONLY_TOOLS) == {
        "import_openapi", "propose_api_dependency", "create_api_business_flow", "run_preflight",
        "create_test_suite", "create_test_plan", "start_plan_run",
    }
    for name in READ_ONLY_TOOLS:
        assert name.startswith(("list_", "get_")), name
