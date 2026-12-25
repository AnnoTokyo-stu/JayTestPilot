"""REST 与 MCP 共用的请求/返回契约。"""

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.openapi_import import MAX_DOCUMENT_CHARS


class Page[T](BaseModel):
    items: list[T]
    page: int
    page_size: int
    total: int


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    organization_id: str | None = Field(default=None, max_length=32)


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    organization_id: str
    name: str
    description: str | None
    status: str
    default_environment_id: str | None
    created_at: datetime
    updated_at: datetime


class EnvironmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    base_url: str
    allowed_hosts: list[str] = Field(default_factory=list)
    variables: dict[str, Any] = Field(default_factory=dict)
    secret_refs: dict[str, str] = Field(default_factory=dict)
    allow_dynamic_actions: bool = False
    enabled: bool = True


class EnvironmentUpdate(BaseModel):
    base_url: str | None = None
    allowed_hosts: list[str] | None = None
    variables: dict[str, Any] | None = None
    secret_refs: dict[str, str] | None = None
    allow_dynamic_actions: bool | None = None
    enabled: bool | None = None


class EnvironmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    name: str
    base_url: str
    allowed_hosts: list[str]
    variables: dict[str, Any]
    secret_refs: dict[str, str]
    allow_dynamic_actions: bool
    enabled: bool
    version: int
    created_at: datetime
    updated_at: datetime


class TaskCreate(BaseModel):
    project_id: str
    environment_id: str
    task_type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    task_id: str = Field(validation_alias="id")
    project_id: str
    environment_id: str
    environment_snapshot_id: str
    environment_version: int | None = None
    task_type: str
    status: str
    idempotency_key: str
    requires_approval: bool
    attempt_count: int
    reason_code: str | None
    run_ids: list[str] = Field(default_factory=list)
    cancel_requested: bool = False
    approval: "ApprovalOut | None" = None
    created_at: datetime
    updated_at: datetime


class ApprovalCreate(BaseModel):
    approver: str = Field(min_length=1, max_length=200)
    approved_execution_version: str = Field(min_length=1, max_length=128)
    note: str | None = None


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    approver: str
    approved_execution_version: str
    note: str | None
    approved_at: datetime


TaskOut.model_rebuild()


AssetText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]+$")]
DependencyStatus = Literal["PROPOSED", "CONFIRMED", "REJECTED"]
DependencyType = Literal["TOKEN", "RESPONSE_FIELD", "PATH_PARAM", "BUSINESS"]


class ApiSpecImport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: AssetText
    source: AssetText
    format: Literal["json", "yaml"]
    content: str = Field(min_length=1, max_length=MAX_DOCUMENT_CHARS)


class ApiSpecOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    source: str
    title: str
    openapi_version: str
    document_version: str
    revision: int
    digest: str
    created_at: datetime


class ApiSpecDetail(ApiSpecOut):
    document: dict


class ApiOperationNode(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    api_spec_id: str
    operation_id: str
    method: str
    path: str


class ApiOperationOut(ApiOperationNode):
    summary: str | None
    parameters: list[dict]
    request_body: dict | None
    responses: dict
    security: list[dict]


class ApiDependencyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: AssetText
    source_endpoint_id: AssetText
    target_endpoint_id: AssetText
    dependency_type: DependencyType = "RESPONSE_FIELD"
    mapping: dict[AssetText, AssetText] = Field(min_length=1, max_length=50)
    source: Literal["MANUAL", "AI_SUGGESTED"] = "MANUAL"
    source_ref: AssetText | None = None


class ApiDependencyReview(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["CONFIRMED", "REJECTED"]
    note: AssetText | None = None


class ApiDependencyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    source_endpoint_id: str
    target_endpoint_id: str
    dependency_type: DependencyType
    mapping: dict
    source: Literal["OPENAPI", "MANUAL", "AI_SUGGESTED"]
    source_ref: str | None
    status: DependencyStatus
    reviewed_by: str | None
    review_note: str | None
    reviewed_at: datetime | None


class ApiDependencyGraph(BaseModel):
    nodes: list[ApiOperationNode]
    edges: list[ApiDependencyOut]
