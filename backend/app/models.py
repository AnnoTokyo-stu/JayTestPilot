"""项目、环境、环境快照、任务、审批与审计的数据模型。

归属键：除 projects 外的业务表都带 project_id。
执行记录与快照不被当前配置覆盖：environment_snapshots 一次写入后不再更新。
Secret 只保存受控引用，见 app.security.secrets。
"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, TimestampMixin
from app.knowledge_embeddings import KnowledgeVector

DEFAULT_ORGANIZATION_ID = "org_default"


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("kind IN ('human', 'mcp', 'ci', 'runner')", name="ck_account_kind"),
        UniqueConstraint("oidc_issuer", "oidc_subject", name="uq_accounts_oidc_identity"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    actor: Mapped[str] = mapped_column(String(80), unique=True)
    kind: Mapped[str] = mapped_column(String(12))
    token_sha256: Mapped[str] = mapped_column(String(64), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    oidc_issuer: Mapped[str | None] = mapped_column(String(400))
    oidc_subject: Mapped[str | None] = mapped_column(String(255))


class OidcChallenge(Base):
    __tablename__ = "oidc_challenges"

    state_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    browser_hash: Mapped[str] = mapped_column(String(64))
    nonce: Mapped[str] = mapped_column(String(64))
    verifier: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class DashboardSession(Base):
    __tablename__ = "dashboard_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), index=True)
    issuer: Mapped[str] = mapped_column(String(400))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class OrganizationMember(Base):
    __tablename__ = "organization_members"
    __table_args__ = (
        CheckConstraint("role IN ('admin', 'member')", name="ck_organization_member_role"),
    )

    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"), primary_key=True, index=True)
    role: Mapped[str] = mapped_column(String(12))


class ProjectMember(Base):
    __tablename__ = "project_members"
    __table_args__ = (
        ForeignKeyConstraint(
            ["organization_id", "project_id"], ["projects.organization_id", "projects.id"],
            name="fk_project_member_project",
        ),
        ForeignKeyConstraint(
            ["organization_id", "account_id"],
            ["organization_members.organization_id", "organization_members.account_id"],
            name="fk_project_member_organization_member", ondelete="CASCADE",
        ),
        CheckConstraint(
            "role IN ('admin', 'operator', 'reviewer', 'viewer')", name="ck_project_member_role",
        ),
    )

    project_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    account_id: Mapped[str] = mapped_column(String(32), primary_key=True, index=True)
    organization_id: Mapped[str] = mapped_column(String(32))
    role: Mapped[str] = mapped_column(String(12))


class Project(Base, TimestampMixin):
    __tablename__ = "projects"
    __table_args__ = (
        UniqueConstraint("organization_id", "id", name="uq_projects_organization_id"),
        UniqueConstraint("organization_id", "name", name="uq_projects_organization_name"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id"), server_default=DEFAULT_ORGANIZATION_ID,
    )
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, default=None)
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE")
    default_environment_id: Mapped[str | None] = mapped_column(String(32), default=None)


class ProjectModelConfig(Base):
    __tablename__ = "project_model_configs"

    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), primary_key=True)
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(120))
    secret_ref: Mapped[str] = mapped_column(String(64))
    revision: Mapped[int]


class CiBuild(Base, TimestampMixin):
    __tablename__ = "ci_builds"
    __table_args__ = (
        UniqueConstraint("project_id", "source", "build", "attempt", name="uq_ci_build"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    source: Mapped[str] = mapped_column(String(64))
    build: Mapped[str] = mapped_column(String(128))
    attempt: Mapped[int]
    result: Mapped[dict] = mapped_column(JSON)


class DefectCandidate(Base, TimestampMixin):
    __tablename__ = "defect_candidates"
    __table_args__ = (
        UniqueConstraint("project_id", "run_id", "step_id", name="uq_defect_candidate_source"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    run_id: Mapped[str] = mapped_column(ForeignKey("execution_runs.id"))
    step_id: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(200))
    state: Mapped[str] = mapped_column(String(16))
    fingerprint: Mapped[dict] = mapped_column(JSON)
    review_note: Mapped[str | None] = mapped_column(String(1000))
    duplicate_of: Mapped[str | None] = mapped_column(ForeignKey("defect_candidates.id"))
    issue_url: Mapped[str | None] = mapped_column(String(1000))
    lifecycle: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")
    external_issue: Mapped[dict] = mapped_column(JSON, default=dict, server_default="{}")


class RunnerNode(Base):
    __tablename__ = "runner_nodes"

    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    project_ids: Mapped[list] = mapped_column(JSON)
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resources: Mapped[dict] = mapped_column(JSON, default=dict)
    draining: Mapped[bool] = mapped_column(Boolean, default=False)


class PerformanceRun(Base, TimestampMixin):
    __tablename__ = "performance_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("environment_snapshots.id"))
    state: Mapped[str] = mapped_column(String(20))
    scenario: Mapped[dict] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String(64))
    approved_digest: Mapped[str | None] = mapped_column(String(64))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    result: Mapped[dict | None] = mapped_column(JSON)
    cleanup: Mapped[str | None] = mapped_column(String(20))
    node_count: Mapped[int | None] = mapped_column(Integer)


class PerformanceShard(Base):
    __tablename__ = "performance_shards"

    run_id: Mapped[str] = mapped_column(ForeignKey("performance_runs.id"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    node_id: Mapped[str] = mapped_column(ForeignKey("runner_nodes.id"), index=True)
    state: Mapped[str] = mapped_column(String(20))
    rate: Mapped[int]
    vus: Mapped[int]
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict | None] = mapped_column(JSON)
    cleanup: Mapped[str | None] = mapped_column(String(20))


class SyntheticPilotRun(Base, TimestampMixin):
    __tablename__ = "synthetic_pilot_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("environment_snapshots.id"))
    created_by: Mapped[str] = mapped_column(ForeignKey("accounts.id"))
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("accounts.id"), index=True)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    state: Mapped[str] = mapped_column(String(20))
    scenario: Mapped[dict] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String(64))
    approved_digest: Mapped[str | None] = mapped_column(String(64))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    result: Mapped[dict | None] = mapped_column(JSON)
    screenshot: Mapped[bytes | None] = mapped_column(LargeBinary)


class CollaborationRound(Base, TimestampMixin):
    __tablename__ = "collaboration_rounds"
    __table_args__ = (UniqueConstraint("project_id", "digest", name="uq_collaboration_round"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    digest: Mapped[str] = mapped_column(String(64))
    metadata_json: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)


class Environment(Base, TimestampMixin):
    __tablename__ = "environments"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_environments_project_name"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    base_url: Mapped[str] = mapped_column(String(500))
    allowed_hosts: Mapped[list] = mapped_column(JSON, default=list)
    variables: Mapped[dict] = mapped_column(JSON, default=dict)
    secret_refs: Mapped[dict] = mapped_column(JSON, default=dict)
    allow_dynamic_actions: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    version: Mapped[int] = mapped_column(Integer, default=1)


class EnvironmentSnapshot(Base):
    """任务创建时写入的环境快照，之后不再修改。"""

    __tablename__ = "environment_snapshots"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"), index=True)
    environment_id: Mapped[str] = mapped_column(String(32), ForeignKey("environments.id"))
    environment_version: Mapped[int] = mapped_column(Integer)
    base_url: Mapped[str] = mapped_column(String(500))
    allowed_hosts: Mapped[list] = mapped_column(JSON, default=list)
    variables: Mapped[dict] = mapped_column(JSON, default=dict)
    secret_refs: Mapped[dict] = mapped_column(JSON, default=dict)
    allow_dynamic_actions: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AgentTask(Base, TimestampMixin):
    __tablename__ = "agent_tasks"
    __table_args__ = (
        UniqueConstraint(
            "project_id", "task_type", "idempotency_key", name="uq_agent_tasks_idempotency"
        ),
        UniqueConstraint("preflight_id", name="uq_task_preflight"),
        UniqueConstraint("web_artifact_id", name="uq_task_web_artifact"),
        UniqueConstraint("plan_run_id", "plan_position", name="uq_task_plan_position"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"), index=True)
    environment_id: Mapped[str] = mapped_column(String(32), ForeignKey("environments.id"))
    environment_snapshot_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("environment_snapshots.id")
    )
    task_type: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(200))
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    requires_approval: Mapped[bool] = mapped_column(Boolean, default=False)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    reason_code: Mapped[str | None] = mapped_column(String(64), default=None)
    preflight_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("preflight_runs.id"))
    web_artifact_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("web_artifacts.id"))
    plan_run_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("plan_runs.id", name="fk_task_plan_run")
    )
    plan_position: Mapped[int | None] = mapped_column(Integer)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")


class TaskApproval(Base):
    """正式执行的审批记录：谁批准、批准了哪个执行版本。"""

    __tablename__ = "task_approvals"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"), index=True)
    task_id: Mapped[str] = mapped_column(String(32), ForeignKey("agent_tasks.id"), index=True)
    approver: Mapped[str] = mapped_column(String(200))
    approved_execution_version: Mapped[str] = mapped_column(String(128))
    note: Mapped[str | None] = mapped_column(Text, default=None)
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str | None] = mapped_column(String(32), default=None, index=True)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(64))
    resource_type: Mapped[str] = mapped_column(String(64))
    resource_ref: Mapped[str] = mapped_column(String(200))
    request_id: Mapped[str | None] = mapped_column(String(64), default=None)
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ApiSpec(Base, TimestampMixin):
    __tablename__ = "api_specs"
    __table_args__ = (
        UniqueConstraint("project_id", "source", "digest", name="uq_api_specs_source_digest"),
        UniqueConstraint("project_id", "source", "revision", name="uq_api_specs_source_revision"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    source: Mapped[str] = mapped_column(String(200))
    title: Mapped[str] = mapped_column(Text)
    openapi_version: Mapped[str] = mapped_column(Text)
    document_version: Mapped[str] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer)
    digest: Mapped[str] = mapped_column(String(64))
    document: Mapped[dict] = mapped_column(JSON)


class ApiOperation(Base):
    __tablename__ = "api_operations"
    __table_args__ = (UniqueConstraint("api_spec_id", "operation_id", name="uq_api_operations_spec_id"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    api_spec_id: Mapped[str] = mapped_column(String(32), ForeignKey("api_specs.id"))
    operation_id: Mapped[str] = mapped_column(Text)
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    parameters: Mapped[list] = mapped_column(JSON)
    request_body: Mapped[dict | None] = mapped_column(JSON)
    responses: Mapped[dict] = mapped_column(JSON)
    security: Mapped[list] = mapped_column(JSON)


class ApiDependency(Base, TimestampMixin):
    __tablename__ = "api_dependencies"
    __table_args__ = (UniqueConstraint("project_id", "digest", name="uq_api_dependencies_project_digest"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    source_endpoint_id: Mapped[str] = mapped_column(String(32), ForeignKey("api_operations.id"))
    target_endpoint_id: Mapped[str] = mapped_column(String(32), ForeignKey("api_operations.id"))
    dependency_type: Mapped[str] = mapped_column(String(32))
    mapping: Mapped[dict] = mapped_column(JSON)
    source: Mapped[str] = mapped_column(String(32))
    source_ref: Mapped[str | None] = mapped_column(Text)
    digest: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32))
    reviewed_by: Mapped[str | None] = mapped_column(String(200))
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ApiBusinessFlow(Base, TimestampMixin):
    __tablename__ = "api_business_flows"
    __table_args__ = (UniqueConstraint("project_id", "name", "revision", name="uq_api_flow_revision"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    name: Mapped[str] = mapped_column(String(200))
    revision: Mapped[int] = mapped_column(Integer)
    steps: Mapped[list] = mapped_column(JSON)
    fixtures: Mapped[dict] = mapped_column(JSON)


class PreflightRun(Base, TimestampMixin):
    __tablename__ = "preflight_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"), index=True)
    flow_id: Mapped[str] = mapped_column(String(32), ForeignKey("api_business_flows.id"))
    environment_id: Mapped[str] = mapped_column(String(32), ForeignKey("environments.id"))
    environment_snapshot_id: Mapped[str] = mapped_column(String(32), ForeignKey("environment_snapshots.id"))
    mode: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32))
    issues: Mapped[list] = mapped_column(JSON)
    ir: Mapped[dict | None] = mapped_column(JSON)
    fixture_bindings: Mapped[dict | None] = mapped_column(JSON)
    script: Mapped[str | None] = mapped_column(Text)
    script_sha256: Mapped[str | None] = mapped_column(String(64))
    digest: Mapped[str | None] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ExecutionRun(Base, TimestampMixin):
    __tablename__ = "execution_runs"
    __table_args__ = (UniqueConstraint("task_id", "attempt", name="uq_execution_run_attempt"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    task_id: Mapped[str] = mapped_column(String(32), ForeignKey("agent_tasks.id"))
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    attempt: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32))
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    launch_attempted: Mapped[bool] = mapped_column(Boolean, default=False)
    runner_node_id: Mapped[str | None] = mapped_column(String(48), index=True)
    result_status: Mapped[str | None] = mapped_column(String(32))
    reason_code: Mapped[str | None] = mapped_column(String(64))
    exit_code: Mapped[int | None] = mapped_column(Integer)
    cleanup_status: Mapped[str] = mapped_column(String(32), default="PENDING")
    evidence_status: Mapped[str] = mapped_column(String(32), default="PENDING")
    side_effects: Mapped[str] = mapped_column(String(32), default="NOT_STARTED")


class ExecutionStep(Base):
    __tablename__ = "execution_steps"
    __table_args__ = (UniqueConstraint("run_id", "ordinal", name="uq_execution_step_ordinal"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), ForeignKey("execution_runs.id"))
    ordinal: Mapped[int] = mapped_column(Integer)
    summary: Mapped[dict] = mapped_column(JSON)


class EvidenceArtifact(Base):
    __tablename__ = "evidence_artifacts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), ForeignKey("execution_runs.id"), unique=True)
    kind: Mapped[str] = mapped_column(String(32))
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[dict] = mapped_column(JSON)


class ProjectDocument(Base, TimestampMixin):
    __tablename__ = "project_documents"
    __table_args__ = (UniqueConstraint("project_id", "source", "revision", name="uq_prd_revision"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    source: Mapped[str] = mapped_column(String(200))
    format: Mapped[str] = mapped_column(String(16))
    revision: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    original: Mapped[bytes] = mapped_column(LargeBinary)
    segments: Mapped[list] = mapped_column(JSON)


class KnowledgeSource(Base, TimestampMixin):
    __tablename__ = "knowledge_sources"
    __table_args__ = (
        UniqueConstraint("project_id", "kind", "asset_id", name="uq_knowledge_asset"),
        Index("ix_knowledge_publication", "project_id", "kind", "source", "publication_status"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    kind: Mapped[str] = mapped_column(String(16))
    asset_id: Mapped[str] = mapped_column(String(32))
    source: Mapped[str] = mapped_column(String(200))
    revision: Mapped[int] = mapped_column(Integer)
    digest: Mapped[str] = mapped_column(String(64))
    index_status: Mapped[str] = mapped_column(String(16))
    publication_status: Mapped[str] = mapped_column(String(16))
    visibility: Mapped[str] = mapped_column(String(16))
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    index_error: Mapped[str | None] = mapped_column(Text)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class KnowledgeMaterial(Base, TimestampMixin):
    __tablename__ = "knowledge_materials"
    __table_args__ = (
        UniqueConstraint("project_id", "kind", "source", "revision", name="uq_material_revision"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    kind: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(200))
    revision: Mapped[int] = mapped_column(Integer)
    digest: Mapped[str] = mapped_column(String(64))
    payload: Mapped[dict] = mapped_column(JSON)
    image: Mapped[bytes | None] = mapped_column(LargeBinary)


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"
    __table_args__ = (UniqueConstraint("source_id", "ordinal", name="uq_knowledge_chunk"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    source_id: Mapped[str] = mapped_column(String(32), ForeignKey("knowledge_sources.id"))
    ordinal: Mapped[int] = mapped_column(Integer)
    location: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[str] = mapped_column(KnowledgeVector())


class SkillVersion(Base, TimestampMixin):
    __tablename__ = "skill_versions"
    __table_args__ = (
        UniqueConstraint("project_id", "key", "revision", name="uq_skill_revision"),
        Index("ix_skill_publication", "project_id", "key", "status"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    key: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(24))
    revision: Mapped[int] = mapped_column(Integer)
    checks: Mapped[list] = mapped_column(JSON)
    knowledge_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("knowledge_sources.id"))
    validation: Mapped[dict | None] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    visibility: Mapped[str] = mapped_column(String(16))


class SkillUsage(Base, TimestampMixin):
    __tablename__ = "skill_usages"
    __table_args__ = (
        UniqueConstraint("project_id", "digest", name="uq_skill_usage_digest"),
        Index("ix_skill_usage_version", "project_id", "skill_version_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    skill_version_id: Mapped[str] = mapped_column(String(32), ForeignKey("skill_versions.id"))
    target_id: Mapped[str] = mapped_column(String(32))
    target_kind: Mapped[str] = mapped_column(String(16))
    result: Mapped[dict] = mapped_column(JSON)
    diagnosis: Mapped[dict | None] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String(64))


class DocumentRequirement(Base, TimestampMixin):
    __tablename__ = "document_requirements"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    document_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("project_documents.id"), index=True
    )
    source_location: Mapped[str] = mapped_column(String(80))
    text: Mapped[str] = mapped_column(Text)
    rules: Mapped[list] = mapped_column(JSON)
    unresolved: Mapped[list] = mapped_column(JSON)
    review_status: Mapped[str] = mapped_column(String(32))


class TestCaseVersion(Base, TimestampMixin):
    __tablename__ = "test_case_versions"
    __table_args__ = (UniqueConstraint("case_id", "revision", name="uq_test_case_revision"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    case_id: Mapped[str] = mapped_column(String(32))
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    requirement_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("document_requirements.id"), index=True
    )
    revision: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    source_location: Mapped[str] = mapped_column(String(80))
    scenario: Mapped[str | None] = mapped_column(String(32))
    steps: Mapped[list] = mapped_column(JSON)
    expected: Mapped[str | None] = mapped_column(Text)
    data: Mapped[dict] = mapped_column(JSON)
    review_status: Mapped[str] = mapped_column(String(32))
    reviewed_by: Mapped[str | None] = mapped_column(String(200))


class WebArtifact(Base, TimestampMixin):
    __tablename__ = "web_artifacts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    environment_id: Mapped[str] = mapped_column(String(32), ForeignKey("environments.id"))
    environment_snapshot_id: Mapped[str] = mapped_column(
        String(32), ForeignKey("environment_snapshots.id")
    )
    case_version_id: Mapped[str | None] = mapped_column(
        String(32), ForeignKey("test_case_versions.id"), index=True
    )
    page_snapshot_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("web_artifacts.id"))
    kind: Mapped[str] = mapped_column(String(16))
    ir: Mapped[dict] = mapped_column(JSON)
    detail: Mapped[dict | None] = mapped_column(JSON)
    script: Mapped[str] = mapped_column(Text)
    script_sha256: Mapped[str] = mapped_column(String(64))
    digest: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ExecutionAttachment(Base):
    __tablename__ = "execution_attachments"
    __table_args__ = (UniqueConstraint("run_id", "kind", name="uq_run_attachment_kind"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    run_id: Mapped[str] = mapped_column(String(32), ForeignKey("execution_runs.id"))
    kind: Mapped[str] = mapped_column(String(24))
    sha256: Mapped[str] = mapped_column(String(64))
    data: Mapped[bytes] = mapped_column(LargeBinary)


class TestSuite(Base, TimestampMixin):
    __tablename__ = "test_suites"
    __table_args__ = (UniqueConstraint("project_id", "name", "revision", name="uq_test_suite_revision"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    name: Mapped[str] = mapped_column(String(200))
    revision: Mapped[int] = mapped_column(Integer)
    items: Mapped[list] = mapped_column(JSON)


class TestPlan(Base, TimestampMixin):
    __tablename__ = "test_plans"
    __table_args__ = (UniqueConstraint("project_id", "name", "revision", name="uq_test_plan_revision"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    name: Mapped[str] = mapped_column(String(200))
    revision: Mapped[int] = mapped_column(Integer)
    suite_ids: Mapped[list] = mapped_column(JSON)
    failure_policy: Mapped[str] = mapped_column(String(24))
    max_attempts: Mapped[int] = mapped_column(Integer)


class PlanRun(Base, TimestampMixin):
    __tablename__ = "plan_runs"
    __table_args__ = (
        UniqueConstraint("project_id", "idempotency_key", name="uq_plan_run_key"),
        Index("ix_plan_runs_status_updated", "status", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    idempotency_key: Mapped[str] = mapped_column(String(200))
    request_fingerprint: Mapped[str] = mapped_column(String(64))
    manifest: Mapped[dict] = mapped_column(JSON)
    manifest_sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32))
    reason_code: Mapped[str | None] = mapped_column(String(64))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SharedFixture(Base, TimestampMixin):
    __tablename__ = "shared_fixtures"
    __table_args__ = (
        UniqueConstraint("project_id", "name", "revision", name="uq_shared_fixture_revision"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    name: Mapped[str] = mapped_column(String(200))
    revision: Mapped[int] = mapped_column(Integer)
    values: Mapped[dict] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String(64))
    review_status: Mapped[str] = mapped_column(String(32))
    reviewed_by: Mapped[str | None] = mapped_column(String(200))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_note: Mapped[str | None] = mapped_column(Text)


class AgentEvaluation(Base, TimestampMixin):
    __tablename__ = "agent_evaluations"
    __table_args__ = (
        UniqueConstraint("project_id", "digest", name="uq_agent_evaluation_digest"),
        Index("ix_agent_evaluation_history", "project_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    digest: Mapped[str] = mapped_column(String(64))
    metadata_json: Mapped[dict] = mapped_column(JSON)
    result: Mapped[dict] = mapped_column(JSON)


class ModelInvocation(Base, TimestampMixin):
    __tablename__ = "model_invocations"
    __table_args__ = (UniqueConstraint("project_id", "idempotency_key", name="uq_model_invocation_request"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128))
    fingerprint: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)


class ModelCall(Base, TimestampMixin):
    __tablename__ = "model_calls"
    __table_args__ = (
        UniqueConstraint("project_id", "provider", "reference", name="uq_model_call_reference"),
        UniqueConstraint("project_id", "provider", "receipt_line", name="uq_model_receipt_line"),
        Index("ix_model_call_period", "project_id", "observed_at"),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    task_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("agent_tasks.id"))
    evaluation_id: Mapped[str | None] = mapped_column(String(32), ForeignKey("agent_evaluations.id"))
    provider: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(120))
    reference: Mapped[str] = mapped_column(String(180))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    digest: Mapped[str] = mapped_column(String(64))
    sample_key: Mapped[str | None] = mapped_column(String(110))
    usage: Mapped[dict] = mapped_column(JSON)
    estimate: Mapped[dict | None] = mapped_column(JSON)
    receipt_line: Mapped[str | None] = mapped_column(String(180))
    bill: Mapped[dict | None] = mapped_column(JSON)


class QualityCoverageSnapshot(Base):
    __tablename__ = "quality_coverage_snapshots"
    __table_args__ = (Index("ix_quality_coverage_history", "project_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(32), ForeignKey("projects.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    digest: Mapped[str] = mapped_column(String(64))
    summary: Mapped[dict] = mapped_column(JSON)
    requirements: Mapped[list] = mapped_column(JSON)


class CompatibilityAsset(Base, TimestampMixin):
    __tablename__ = "compatibility_assets"
    __table_args__ = (UniqueConstraint("project_id", "kind", "asset_sha256"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    kind: Mapped[str] = mapped_column(String(16))
    asset_sha256: Mapped[str] = mapped_column(String(64))


class CompatibilityRun(Base, TimestampMixin):
    __tablename__ = "compatibility_runs"

    inputs: Mapped[dict | None] = mapped_column(JSON)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    cleanup: Mapped[str | None] = mapped_column(String(16))

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    asset_id: Mapped[str] = mapped_column(ForeignKey("compatibility_assets.id"))
    snapshot_id: Mapped[str] = mapped_column(ForeignKey("environment_snapshots.id"))
    parameters: Mapped[dict] = mapped_column(JSON)
    digest: Mapped[str] = mapped_column(String(64))
    approved_digest: Mapped[str | None] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(20))
    evidence: Mapped[dict | None] = mapped_column(JSON)


class CompatibilityAttachment(Base):
    __tablename__ = "compatibility_attachments"

    run_id: Mapped[str] = mapped_column(ForeignKey("compatibility_runs.id"), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), primary_key=True)
    data: Mapped[bytes] = mapped_column(LargeBinary)
