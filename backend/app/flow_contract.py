"""Structured inputs, API Test IR and persisted preflight responses."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StringConstraints, model_validator

from app.schemas import AssetText

StepKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,39}$")]
Pointer = Annotated[str, StringConstraints(pattern=r"^(|/(?:[^~\x00]|~[01])*)$", max_length=500)]
Target = Annotated[
    str,
    StringConstraints(pattern=r"^(body|(?:path|query|header|body)\.[^\x00\r\n]+)$", max_length=200),
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class LiteralInput(StrictModel):
    source: Literal["literal"]
    value: JsonValue


class NamedInput(StrictModel):
    source: Literal["fixture", "environment"]
    name: AssetText


class SecretInput(StrictModel):
    source: Literal["secret"]
    name: AssetText
    scheme: Literal["raw", "bearer"] = "raw"


class StepInput(StrictModel):
    source: Literal["step"]
    step: StepKey
    pointer: Pointer
    dependency_id: AssetText
    scheme: Literal["raw", "bearer"] = "raw"


Input = Annotated[
    LiteralInput | NamedInput | SecretInput | StepInput, Field(discriminator="source")
]


class Assertion(StrictModel):
    pointer: Pointer
    equals: JsonValue


class FlowStep(StrictModel):
    key: StepKey
    operation_id: AssetText
    inputs: dict[Target, Input] = Field(default_factory=dict, max_length=60)
    expected_status: int = Field(ge=200, le=599)
    assertions: list[Assertion] = Field(default_factory=list, max_length=30)
    timeout_seconds: int = Field(default=10, ge=1, le=60)


class FlowCreate(StrictModel):
    project_id: AssetText
    name: AssetText
    steps: list[FlowStep] = Field(min_length=1, max_length=30)
    fixtures: dict[AssetText, JsonValue] = Field(default_factory=dict, max_length=40)

    @model_validator(mode="after")
    def unique_keys(self):
        if len({step.key for step in self.steps}) != len(self.steps):
            raise ValueError("flow step keys must be unique")
        return self


class FlowOut(FlowCreate):
    model_config = ConfigDict(from_attributes=True)

    id: str
    revision: int
    created_at: datetime


class FixtureBinding(StrictModel):
    version_id: AssetText
    key: AssetText


class PreflightCreate(StrictModel):
    project_id: AssetText
    flow_id: AssetText
    environment_id: AssetText
    mode: Literal["STATIC", "CONNECTIVITY"] = "STATIC"
    authorize_connectivity: bool = False
    fixture_bindings: dict[AssetText, FixtureBinding] = Field(default_factory=dict, max_length=40)


class ReviewCreate(StrictModel):
    decision: Literal["APPROVE", "REJECT"]
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    note: AssetText | None = None


class Issue(StrictModel):
    code: str
    message: str
    details: dict = Field(default_factory=dict)


class IrValue(StrictModel):
    source: Literal["literal", "step", "secret"]
    value: JsonValue = None
    step: StepKey | None = None
    pointer: Pointer | None = None
    dependency_id: AssetText | None = None
    ref: AssetText | None = None
    scheme: Literal["raw", "bearer"] | None = None


class IrStep(StrictModel):
    key: StepKey
    operation_id: AssetText
    api_spec_id: AssetText
    method: str
    path: str
    inputs: dict[Target, IrValue]
    expected_status: int
    assertions: list[Assertion]
    timeout_seconds: int


class TestIR(StrictModel):
    kind: Literal["api"] = "api"
    schema_version: Literal[1] = 1
    project_id: AssetText
    flow_id: AssetText
    flow_revision: int
    environment_id: AssetText
    environment_version: int
    base_url: str
    steps: list[IrStep]


class PreflightOut(StrictModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    flow_id: str
    environment_id: str
    environment_snapshot_id: str
    mode: str
    status: Literal["PASSED", "FAILED", "BLOCKED"]
    issues: list[Issue]
    fixture_bindings: dict | None = None
    ir: TestIR | None
    script_sha256: str | None
    digest: str | None
    created_at: datetime
    expires_at: datetime
    approval_status: Literal["UNAVAILABLE", "PENDING_REVIEW", "APPROVED", "REJECTED", "STALE"] = (
        "UNAVAILABLE"
    )
    decision: dict | None = None
