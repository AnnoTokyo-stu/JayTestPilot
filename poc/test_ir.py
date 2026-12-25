"""Schema for the phase-0 login scenario."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OpenLogin(Operation):
    action: Literal["open_login"]


class FillCredential(Operation):
    action: Literal["fill_credential"]
    locator: Literal["email", "password"]


class SubmitLogin(Operation):
    action: Literal["submit_login"]
    locator: Literal["login_button"]


class AssertLoggedIn(Operation):
    action: Literal["assert_logged_in"]
    expected: Literal["registered_account_email"]


Step = Annotated[OpenLogin | FillCredential | SubmitLogin | AssertLoggedIn, Field(discriminator="action")]


class LoginIR(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1]
    case_id: Literal["generated_login"]
    purpose: str = Field(min_length=1)
    precondition: Literal["local_juice_shop"]
    test_data: Literal["credentials_fixture"]
    steps: list[Step] = Field(min_length=1)

    @model_validator(mode="after")
    def check_business_assertion(self) -> "LoginIR":
        actions = [step.action for step in self.steps]
        if actions != ["open_login", "fill_credential", "fill_credential", "submit_login", "assert_logged_in"]:
            raise ValueError("login requires navigation, two fields, submit and the account assertion")
        if {step.locator for step in self.steps if isinstance(step, FillCredential)} != {"email", "password"}:
            raise ValueError("login must fill email and password")
        return self
