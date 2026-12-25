"""项目与环境隔离：两项目两环境、错项目组合、越权目标与禁用环境的拒绝证据。"""

import pytest

from tests.conftest import host_of, sut_a_url, sut_b_url

pytestmark = pytest.mark.requires_db

SUT_A = sut_a_url()
SUT_B = sut_b_url()
HOST_A = host_of(SUT_A)
HOST_B = host_of(SUT_B)


def make_project(client, name: str) -> str:
    response = client.post("/api/v1/projects", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def make_environment(client, project_id: str, name: str, base_url: str, **extra) -> dict:
    body = {"name": name, "base_url": base_url, **extra}
    response = client.post(f"/api/v1/projects/{project_id}/environments", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_two_environments_differ_and_default_blocks_dynamic_writes(client, unique):
    project_id = make_project(client, unique("main"))
    env_a = make_environment(
        client,
        project_id,
        "synthetic-a",
        SUT_A,
        variables={"ORDER_CURRENCY": "CNY"},
        secret_refs={"ORDER_TOKEN": "env:SUT_A_ORDER_TOKEN"},
    )
    env_b = make_environment(
        client,
        project_id,
        "synthetic-b",
        SUT_B,
        variables={"ORDER_CURRENCY": "USD"},
        secret_refs={"ORDER_TOKEN": "env:SUT_B_ORDER_TOKEN"},
    )

    # 两个环境可区分：地址、允许目标与普通变量都不同。
    assert env_a["base_url"] != env_b["base_url"]
    assert env_a["allowed_hosts"] == [HOST_A]
    assert env_b["allowed_hosts"] == [HOST_B]
    assert env_a["variables"]["ORDER_CURRENCY"] != env_b["variables"]["ORDER_CURRENCY"]
    # 动态业务写入默认关闭。
    assert env_a["allow_dynamic_actions"] is False
    assert env_b["allow_dynamic_actions"] is False

    listed = client.get(f"/api/v1/projects/{project_id}/environments").json()
    assert {e["id"] for e in listed["items"]} == {env_a["id"], env_b["id"]}
    assert listed["total"] == 2


def test_cross_project_environment_access_is_rejected(client, unique):
    main_id = make_project(client, unique("main"))
    other_id = make_project(client, unique("other"))
    env = make_environment(client, main_id, "synthetic-a", SUT_A)

    # 用辅助项目去取主项目的环境：必须拒绝。
    response = client.get(f"/api/v1/environments/{env['id']}", params={"project_id": other_id})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "PROJECT_SCOPE_MISMATCH"

    # 用正确项目取同一环境：通过。
    ok = client.get(f"/api/v1/environments/{env['id']}", params={"project_id": main_id})
    assert ok.status_code == 200
    assert ok.json()["id"] == env["id"]


def test_task_submission_rejects_wrong_project_environment_pair(client, unique):
    main_id = make_project(client, unique("main"))
    other_id = make_project(client, unique("other"))
    env = make_environment(client, main_id, "synthetic-a", SUT_A)

    response = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": unique("key")},
        json={
            "project_id": other_id,
            "environment_id": env["id"],
            "task_type": "noop_probe",
            "payload": {},
        },
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "PROJECT_SCOPE_MISMATCH"


def test_target_outside_allowlist_is_rejected(client, unique):
    project_id = make_project(client, unique("main"))
    env = make_environment(client, project_id, "synthetic-a", SUT_A)

    response = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": unique("key")},
        json={
            "project_id": project_id,
            "environment_id": env["id"],
            "task_type": "noop_probe",
            # sut-b 的地址不在 sut-a 环境的允许目标里。
            "payload": {"targets": [SUT_B + "/orders"]},
        },
    )
    assert response.status_code == 403
    body = response.json()["error"]
    assert body["code"] == "TARGET_NOT_AUTHORIZED"
    assert body["details"]["allowed_hosts"] == [HOST_A]


def test_dynamic_actions_rejected_unless_environment_authorizes(client, unique):
    project_id = make_project(client, unique("main"))
    env = make_environment(client, project_id, "synthetic-a", SUT_A)

    rejected = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": unique("key")},
        json={
            "project_id": project_id,
            "environment_id": env["id"],
            "task_type": "noop_probe",
            "payload": {"dynamic_actions": True},
        },
    )
    assert rejected.status_code == 403
    assert rejected.json()["error"]["code"] == "DYNAMIC_ACTIONS_NOT_AUTHORIZED"

    # 显式放开后同一请求被接受，并且环境版本递增以触发重新审批。
    patched = client.patch(
        f"/api/v1/environments/{env['id']}",
        params={"project_id": project_id},
        json={"allow_dynamic_actions": True},
    )
    assert patched.status_code == 200
    assert patched.json()["version"] == env["version"] + 1

    accepted = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": unique("key")},
        json={
            "project_id": project_id,
            "environment_id": env["id"],
            "task_type": "noop_probe",
            "payload": {"dynamic_actions": True},
        },
    )
    assert accepted.status_code == 202


def test_disabled_environment_rejects_new_tasks(client, unique):
    project_id = make_project(client, unique("main"))
    env = make_environment(client, project_id, "synthetic-a", SUT_A)
    assert client.patch(
        f"/api/v1/environments/{env['id']}",
        params={"project_id": project_id},
        json={"enabled": False},
    ).status_code == 200

    response = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": unique("key")},
        json={
            "project_id": project_id,
            "environment_id": env["id"],
            "task_type": "noop_probe",
            "payload": {},
        },
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ENVIRONMENT_DISABLED"


def test_environment_change_only_affects_new_tasks(client, unique):
    """切换环境配置只影响新任务：旧任务仍指向旧快照。"""
    project_id = make_project(client, unique("main"))
    env = make_environment(client, project_id, "synthetic-a", SUT_A)

    first = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": unique("key")},
        json={
            "project_id": project_id,
            "environment_id": env["id"],
            "task_type": "noop_probe",
            "payload": {},
        },
    ).json()
    assert first["environment_version"] == 1

    assert client.patch(
        f"/api/v1/environments/{env['id']}",
        params={"project_id": project_id},
        json={"allowed_hosts": ["127.0.0.1:9999"]},
    ).status_code == 200

    second = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": unique("key")},
        json={
            "project_id": project_id,
            "environment_id": env["id"],
            "task_type": "noop_probe",
            "payload": {},
        },
    ).json()

    assert second["environment_version"] == 2
    # 旧任务重查仍是旧快照版本，没有被新配置改写。
    reread = client.get(f"/api/v1/tasks/{first['task_id']}").json()
    assert reread["environment_version"] == 1


def test_cross_project_environment_update_is_rejected_without_side_effects(client, unique):
    """越权更新环境被拒绝，且资源状态保持不变。"""
    main_id = make_project(client, unique("main"))
    other_id = make_project(client, unique("other"))
    env = make_environment(client, main_id, "synthetic-a", SUT_A)

    rejected = client.patch(
        f"/api/v1/environments/{env['id']}",
        params={"project_id": other_id},
        json={"base_url": SUT_B, "allow_dynamic_actions": True},
    )
    assert rejected.status_code == 403
    assert rejected.json()["error"]["code"] == "PROJECT_SCOPE_MISMATCH"

    # 地址、允许清单、动态写入开关与版本都没有被改动。
    after = client.get(f"/api/v1/environments/{env['id']}", params={"project_id": main_id}).json()
    assert after["base_url"] == env["base_url"]
    assert after["allowed_hosts"] == env["allowed_hosts"]
    assert after["allow_dynamic_actions"] is False
    assert after["version"] == env["version"]
    assert after["updated_at"] == env["updated_at"]


def test_cross_project_approval_is_rejected_without_side_effects(client, unique):
    """越权审批被拒绝，任务状态与审批记录都不变。"""
    main_id = make_project(client, unique("main"))
    other_id = make_project(client, unique("other"))
    env = make_environment(client, main_id, "synthetic-a", SUT_A)

    task = client.post(
        "/api/v1/tasks",
        headers={"Idempotency-Key": unique("key")},
        json={
            "project_id": main_id,
            "environment_id": env["id"],
            "task_type": "api_business_flow_run",
            "payload": {},
        },
    ).json()
    assert task["status"] == "PENDING_REVIEW"

    rejected = client.post(
        f"/api/v1/tasks/{task['task_id']}/approve",
        params={"project_id": other_id},
        json={"approver": "someone-else", "approved_execution_version": "flow@v1"},
    )
    assert rejected.status_code == 403
    assert rejected.json()["error"]["code"] == "PROJECT_SCOPE_MISMATCH"

    after = client.get(
        f"/api/v1/tasks/{task['task_id']}", params={"project_id": main_id}
    ).json()
    assert after["status"] == "PENDING_REVIEW"
    assert after["approval"] is None
