"""产品侧测试的共享夹具。

集成测试需要 Compose 中的 PostgreSQL。缺少数据库时跳过并给出明确原因，
不伪造通过结果（AGENTS.md §3）。等待一律用带超时的轮询，不用固定 sleep。
"""

import os
import time
import uuid
from collections.abc import Callable, Iterator
from urllib.parse import urlparse

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

DEFAULT_DB = "postgresql+psycopg://JayTestPilot:JayTestPilot@127.0.0.1:5432/JayTestPilot"
# 两个本地合成环境。宿主上走回环发布端口，Compose 内部走服务名。
DEFAULT_SUT_A = "http://127.0.0.1:8001"
DEFAULT_SUT_B = "http://127.0.0.1:8002"


def sut_a_url() -> str:
    return os.environ.get("JayTestPilot_SUT_A_BASE_URL", DEFAULT_SUT_A)


def sut_b_url() -> str:
    return os.environ.get("JayTestPilot_SUT_B_BASE_URL", DEFAULT_SUT_B)


def api_base_url() -> str:
    """真实运行的 FastAPI 地址。并发用例必须打真实服务，TestClient 会串行化请求。"""
    return os.environ.get("JayTestPilot_API_BASE_URL", "http://127.0.0.1:8000")


def host_of(url: str) -> str:
    return urlparse(url).netloc


def pytest_configure(config: pytest.Config) -> None:
    os.environ.setdefault("JayTestPilot_DATABASE_URL", DEFAULT_DB)


@pytest.fixture(scope="session")
def database_url() -> str:
    return os.environ.get("JayTestPilot_DATABASE_URL", DEFAULT_DB)


@pytest.fixture(scope="session")
def database_ready(database_url: str) -> str:
    from app.db import get_engine

    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1 FROM projects LIMIT 1"))
    except Exception as exc:  # noqa: BLE001
        pytest.skip(
            f"PostgreSQL 不可用或未迁移（{type(exc).__name__}）。"
            "先运行 docker compose -f infrastructure/compose/compose.yaml up -d postgres redis "
            "与 alembic upgrade head"
        )
    return database_url


@pytest.fixture
def client(database_ready: str) -> Iterator[TestClient]:
    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def live_api(database_ready: str) -> Iterator[httpx.Client]:
    """连到真实运行的 api 服务。未启动时跳过，不用 TestClient 冒充并发。"""
    base_url = api_base_url()
    with httpx.Client(base_url=base_url, timeout=30.0) as client:
        try:
            client.get("/healthz").raise_for_status()
        except Exception as exc:  # noqa: BLE001
            pytest.skip(
                f"真实 api 服务不可达（{base_url}，{type(exc).__name__}）。先启动 Compose 的 api 服务"
            )
        yield client


@pytest.fixture
def unique() -> Callable[[str], str]:
    def _unique(prefix: str) -> str:
        return f"{prefix}-{uuid.uuid4().hex[:10]}"

    return _unique


def wait_until(predicate: Callable[[], bool], *, timeout: float = 30.0, interval: float = 0.2) -> bool:
    """轮询直到条件成立或超时。返回条件是否成立。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False
