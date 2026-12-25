"""运行配置。所有敏感值只从环境变量读取，仓库内不保存明文。"""

from functools import lru_cache
from typing import Literal

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JayTestPilot_", extra="ignore")

    database_url: str = "postgresql+psycopg://JayTestPilot:JayTestPilot@127.0.0.1:5432/JayTestPilot"
    redis_url: str = "redis://127.0.0.1:6379/0"
    log_level: str = "INFO"
    knowledge_model_dir: str = "/opt/knowledge-model"
    access_mode: Literal["local", "token", "enterprise"] = "local"
    enterprise_bootstrap_sha256: SecretStr = SecretStr("")
    runner_token: SecretStr = SecretStr("")
    runner_node_id: str = ""
    runner_performance_only: bool = False
    runner_project_limit: int = 2
    oidc_issuer: str = ""
    oidc_client_id: str = ""
    oidc_client_secret: SecretStr = SecretStr("")
    oidc_redirect_uri: str = ""
    access_grants: SecretStr = SecretStr("")
    mcp_token: SecretStr = SecretStr("")
    model_secrets: SecretStr = SecretStr("")
    target_grants: SecretStr = SecretStr("{}")
    model_routes: SecretStr = SecretStr("{}")
    vault_url: str = ""
    vault_token: SecretStr = SecretStr("")
    ci_sources: SecretStr = SecretStr("")
    defect_issue_hosts: str = ""
    defect_connectors: SecretStr = SecretStr("{}")
    # 任务默认不允许动态业务写入，环境必须显式放开。
    allow_dynamic_actions_default: bool = False
    runner_image: str = "jaytestpilot-api-runner:p1-05"
    web_runner_image: str = "jaytestpilot-web-runner:p1-06"
    perf_enabled: bool = False
    pilot_enabled: bool = False
    jmeter_runner_image: str = "jaytestpilot-jmeter:p6"
    postman_runner_image: str = "jaytestpilot-postman:p623-389c22a28d"
    perf_runner_image: str = "jaytestpilot-perf-runner:p3"
    runner_network_a: str = "jaytestpilot_runner_a"
    runner_network_b: str = "jaytestpilot_runner_b"
    runner_network_web: str = "jaytestpilot_runner_web"


@lru_cache
def get_settings() -> Settings:
    return Settings()
