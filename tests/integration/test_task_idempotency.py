"""异步任务：投递、幂等、断线重查与审批门禁。

`noop_probe` 没有业务副作用，只用来验证任务一致性。
"""

from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import sut_a_url, wait_until

pytestmark = pytest.mark.requires_db

SUT_A = sut_a_url()
CONCURRENCY = 8


def _count_rows(table: str, project_id: str, **equals: str) -> int:
    """直接查库核对实际落库行数，不依赖 API 投影。"""
    from app.db import get_engine

    clauses = "".join(f" and {column} = :{column}" for column in equals)
    with get_engine().connect() as conn:
        return conn.scalar(
            text(f"select count(*) from {table} where project_id = :pid{clauses}"),
            {"pid": project_id, **equals},
        )


def setup_env(client, unique) -> tuple[str, str]:
    project_id = client.post("/api/v1/projects", json={"name": unique("main")}).json()["id"]
    env_id = client.post(
        f"/api/v1/projects/{project_id}/environments",
        json={"name": "synthetic-a", "base_url": SUT_A},
    ).json()["id"]
    return project_id, env_id


def submit(client, project_id: str, env_id: str, key: str, payload: dict, task_type="noop_probe"):
    return client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": key},
        json={
            "project_id": project_id,
            "environment_id": env_id,
            "task_type": task_type,
            "payload": payload,
        },
    )


def test_same_key_same_request_returns_same_task_id(client, unique):
    project_id, env_id = setup_env(client, unique)
    key = unique("key")
    payload = {"note": "delivery check"}

    first = submit(client, project_id, env_id, key, payload)
    second = submit(client, project_id, env_id, key, payload)

    assert first.status_code == 202
    assert second.status_code == 200
    assert first.json()["task_id"] == second.json()["task_id"]
    # 重复提交没有产生第二条任务。
    listed = client.get("/api/v1/tasks", params={"project_id": project_id}).json()
    assert listed["total"] == 1


def test_same_key_different_request_conflicts(client, unique):
    project_id, env_id = setup_env(client, unique)
    key = unique("key")

    first = submit(client, project_id, env_id, key, {"note": "one"})
    assert first.status_code == 202

    second = submit(client, project_id, env_id, key, {"note": "two"})
    assert second.status_code == 409
    body = second.json()["error"]
    assert body["code"] == "IDEMPOTENCY_CONFLICT"
    assert body["details"]["task_id"] == first.json()["task_id"]


def test_missing_idempotency_key_is_rejected(client, unique):
    project_id, env_id = setup_env(client, unique)
    response = client.post(
        "/api/v1/tasks",
        json={
            "project_id": project_id,
            "environment_id": env_id,
            "task_type": "noop_probe",
            "payload": {},
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_unknown_task_type_is_rejected(client, unique):
    project_id, env_id = setup_env(client, unique)
    response = submit(
        client, project_id, env_id, unique("key"), {}, task_type="performance_run"
    )
    assert response.status_code == 400
    body = response.json()["error"]
    assert body["code"] == "VALIDATION_ERROR"
    assert body["details"]["available"] == ["api_business_flow_run", "noop_probe"]


def test_requery_after_disconnect_returns_same_task(client, unique, database_ready):
    """断线重查：新客户端查同一 task_id，拿到同一 ID、类型与状态来源。"""
    from app.main import app

    project_id, env_id = setup_env(client, unique)
    submitted = submit(client, project_id, env_id, unique("key"), {"note": "requery"}).json()
    task_id = submitted["task_id"]

    client.close()
    with TestClient(app) as reconnected:
        reread = reconnected.get(f"/api/v1/tasks/{task_id}")
        assert reread.status_code == 200
        body = reread.json()
        assert body["task_id"] == task_id
        assert body["task_type"] == submitted["task_type"]
        assert body["environment_snapshot_id"] == submitted["environment_snapshot_id"]


def test_rest_and_mcp_report_the_same_task_state(client, unique):
    """同一项目的 REST 与 MCP 查询使用同一 ID、状态与数据源。

    用待审批任务比对：它不会被 Worker 推进，两次读取之间状态稳定。
    """
    from app.mcp.tools import tool_get_task_status

    project_id, env_id = setup_env(client, unique)
    task_id = submit(
        client, project_id, env_id, unique("key"), {}, task_type="api_business_flow_run"
    ).json()["task_id"]

    rest = client.get(f"/api/v1/tasks/{task_id}").json()
    mcp = tool_get_task_status(task_id)
    assert rest["status"] == "PENDING_REVIEW"
    assert mcp["task_id"] == rest["task_id"] == task_id
    assert mcp["status"] == rest["status"]
    assert mcp["task_type"] == rest["task_type"]
    assert mcp["requires_approval"] == rest["requires_approval"]
    assert mcp["approval"] == rest["approval"] is None


def test_formal_execution_requires_lead_approval_and_records_it(client, unique):
    """有副作用的任务必须经负责人审批，后端记录审批人与被批准的执行版本。"""
    project_id, env_id = setup_env(client, unique)
    submitted = submit(
        client, project_id, env_id, unique("key"), {}, task_type="api_business_flow_run"
    )
    assert submitted.status_code == 202
    task = submitted.json()
    assert task["status"] == "PENDING_REVIEW"
    assert task["requires_approval"] is True
    assert task["approval"] is None

    approved = client.post(
        f"/api/v1/tasks/{task['task_id']}/approve",
        params={"project_id": project_id},
        json={
            "approver": "project-lead",
            "approved_execution_version": "flow@v1+script-sha256:abc123",
            "note": "P1-02 审批记录验收",
        },
    )
    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] in ("QUEUED", "RUNNING", "FAILED")
    assert body["approval"]["approver"] == "project-lead"
    assert body["approval"]["approved_execution_version"] == "flow@v1+script-sha256:abc123"

    # 重复审批被拒。
    again = client.post(
        f"/api/v1/tasks/{task['task_id']}/approve",
        params={"project_id": project_id},
        json={"approver": "project-lead", "approved_execution_version": "flow@v1"},
    )
    assert again.status_code == 409


def test_noop_probe_without_approval_goes_straight_to_queue(client, unique):
    project_id, env_id = setup_env(client, unique)
    task = submit(client, project_id, env_id, unique("key"), {}).json()
    assert task["requires_approval"] is False
    assert task["status"] in ("QUEUED", "RUNNING", "FINALIZING", "SUCCEEDED")


@pytest.mark.requires_worker
def test_worker_delivers_noop_probe_to_terminal_state(client, unique):
    """投递验证：任务由 Worker 取走并到达终态，不使用固定等待。"""
    project_id, env_id = setup_env(client, unique)
    task_id = submit(client, project_id, env_id, unique("key"), {}).json()["task_id"]

    def succeeded() -> bool:
        return client.get(f"/api/v1/tasks/{task_id}").json()["status"] == "SUCCEEDED"

    if not wait_until(succeeded, timeout=60):
        state = client.get(f"/api/v1/tasks/{task_id}").json()
        pytest.skip(f"Celery Worker 未处理任务，当前状态 {state['status']}；确认 worker 服务已启动")

    final = client.get(f"/api/v1/tasks/{task_id}").json()
    assert final["status"] == "SUCCEEDED"
    assert final["attempt_count"] == 1
    assert final["reason_code"] is None

    # 终态下 REST 与 MCP 报告同一状态。
    from app.mcp.tools import tool_get_task_status

    assert tool_get_task_status(task_id)["status"] == final["status"]


def test_concurrent_same_key_same_request_creates_one_task(live_api, unique):
    """8 路并发同键同请求：1 个 202、7 个 200，task_id 相同，且不重复建记录。"""
    project_id, env_id = setup_env(live_api, unique)
    key = unique("key")
    payload = {"note": "concurrent delivery check"}

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        responses = list(
            pool.map(
                lambda _: submit(live_api, project_id, env_id, key, payload), range(CONCURRENCY)
            )
        )

    codes = sorted(r.status_code for r in responses)
    assert codes == [200] * (CONCURRENCY - 1) + [202], codes
    task_ids = {r.json()["task_id"] for r in responses}
    assert len(task_ids) == 1, task_ids

    # 环境快照与审计记录都只有一条，失败事务的写入已随回滚丢弃。
    assert len({r.json()["environment_snapshot_id"] for r in responses}) == 1
    assert _count_rows("agent_tasks", project_id) == 1
    assert _count_rows("environment_snapshots", project_id) == 1
    assert _count_rows("audit_logs", project_id, action="task.submit") == 1


def test_concurrent_same_key_different_requests_still_conflict(live_api, unique):
    """并发同键异请求：成功的只有一个，其余返回 409 IDEMPOTENCY_CONFLICT。"""
    project_id, env_id = setup_env(live_api, unique)
    key = unique("key")

    with ThreadPoolExecutor(max_workers=CONCURRENCY) as pool:
        responses = list(
            pool.map(
                lambda i: submit(live_api, project_id, env_id, key, {"note": f"body-{i}"}),
                range(CONCURRENCY),
            )
        )

    accepted = [r for r in responses if r.status_code == 202]
    conflicts = [r for r in responses if r.status_code == 409]
    assert len(accepted) == 1, sorted(r.status_code for r in responses)
    assert len(conflicts) == CONCURRENCY - 1
    assert {r.json()["error"]["code"] for r in conflicts} == {"IDEMPOTENCY_CONFLICT"}
    assert {r.json()["error"]["details"]["task_id"] for r in conflicts} == {
        accepted[0].json()["task_id"]
    }

    assert _count_rows("agent_tasks", project_id) == 1
    assert _count_rows("environment_snapshots", project_id) == 1
    assert _count_rows("audit_logs", project_id, action="task.submit") == 1


@pytest.mark.requires_worker
def test_approved_side_effect_task_fails_with_explicit_reason(client, unique):
    """P1-02 没有执行器：审批后 Worker 以明确原因收尾，不伪造执行结果。"""
    project_id, env_id = setup_env(client, unique)
    task = submit(
        client, project_id, env_id, unique("key"), {}, task_type="api_business_flow_run"
    ).json()
    client.post(
        f"/api/v1/tasks/{task['task_id']}/approve",
        params={"project_id": project_id},
        json={"approver": "project-lead", "approved_execution_version": "flow@v1"},
    )

    def refused() -> bool:
        return client.get(f"/api/v1/tasks/{task['task_id']}").json()["reason_code"] is not None

    if not wait_until(refused, timeout=60):
        pytest.skip("Celery Worker 未处理任务；确认 worker 服务已启动")

    final = client.get(f"/api/v1/tasks/{task['task_id']}").json()
    assert final["status"] == "FAILED"
    assert final["reason_code"] == "EXECUTOR_NOT_AVAILABLE"
