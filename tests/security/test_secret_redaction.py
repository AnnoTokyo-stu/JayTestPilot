"""Secret 脱敏：引用之外的明文写不进来，投影与日志也不含明文。"""

import json
import logging

import pytest

from app.core.errors import ValidationFailed
from app.core.logging import JsonFormatter
from app.security.secrets import redact, validate_secret_refs
from tests.conftest import sut_a_url

SUT_A = sut_a_url()
PLAINTEXT = "s3cr3t-not-a-reference"


def test_secret_refs_accepts_only_controlled_references():
    assert validate_secret_refs({"ORDER_TOKEN": "env:SUT_A_ORDER_TOKEN"}) == {
        "ORDER_TOKEN": "env:SUT_A_ORDER_TOKEN"
    }
    assert validate_secret_refs({"DB": "vault:JayTestPilot/db#password"})

    for bad in (PLAINTEXT, "env:lowercase", "", "ENV:NAME", 1234):
        with pytest.raises(ValidationFailed):
            validate_secret_refs({"ORDER_TOKEN": bad})


def test_redact_masks_sensitive_keys_at_any_depth():
    masked = redact(
        {
            "base_url": SUT_A,
            "secret_refs": {"ORDER_TOKEN": "env:X"},
            "nested": [{"password": PLAINTEXT}, {"api_key": PLAINTEXT}],
            "headers": {"Authorization": f"Bearer {PLAINTEXT}"},
        }
    )
    dumped = json.dumps(masked)
    assert PLAINTEXT not in dumped
    assert masked["base_url"] == SUT_A
    assert masked["nested"][0]["password"] == "***"
    assert masked["headers"]["Authorization"] == "***"


def test_structured_log_record_does_not_leak_secret_values():
    record = logging.LogRecord(
        "JayTestPilot.api", logging.INFO, __file__, 1, "environment_created", (), None
    )
    record.secret_refs = {"ORDER_TOKEN": "env:SUT_A_ORDER_TOKEN"}
    record.payload = redact({"password": PLAINTEXT})
    line = JsonFormatter().format(record)
    assert PLAINTEXT not in line
    assert "env:SUT_A_ORDER_TOKEN" in line


@pytest.mark.requires_db
def test_api_rejects_plaintext_and_keeps_projections_clean(client, unique):
    project_id = client.post("/api/v1/projects", json={"name": unique("main")}).json()["id"]

    rejected = client.post(
        f"/api/v1/projects/{project_id}/environments",
        json={
            "name": "synthetic-a",
            "base_url": SUT_A,
            "secret_refs": {"ORDER_TOKEN": PLAINTEXT},
        },
    )
    assert rejected.status_code == 400
    assert rejected.json()["error"]["code"] == "VALIDATION_ERROR"

    # 敏感内容也不能藏在普通变量里。
    in_variables = client.post(
        f"/api/v1/projects/{project_id}/environments",
        json={
            "name": "synthetic-a",
            "base_url": SUT_A,
            "variables": {"ORDER_PASSWORD": PLAINTEXT},
        },
    )
    assert in_variables.status_code == 400

    created = client.post(
        f"/api/v1/projects/{project_id}/environments",
        json={
            "name": "synthetic-a",
            "base_url": SUT_A,
            "secret_refs": {"ORDER_TOKEN": "env:SUT_A_ORDER_TOKEN"},
        },
    )
    assert created.status_code == 201
    assert PLAINTEXT not in created.text

    from app.mcp.tools import tool_get_project_context

    context = json.dumps(tool_get_project_context(project_id), ensure_ascii=False)
    assert PLAINTEXT not in context
    # MCP 只投影引用名，不投影引用值。
    assert "ORDER_TOKEN" in context
    assert "env:SUT_A_ORDER_TOKEN" not in context
