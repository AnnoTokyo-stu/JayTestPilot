"""POC-09's bounded shared request models."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

TaskID = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
SHA256 = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ProjectRequest(Request):
    project_id: Literal["jaytestpilot"]


class LocatorRequest(ProjectRequest):
    target: Literal["login_button", "email", "password"]


class TaskRequest(Request):
    task_id: TaskID


class StartRequest(TaskRequest):
    timeout_seconds: int = Field(default=180, ge=1, le=300)


class Approval(TaskRequest):
    sha256: SHA256
