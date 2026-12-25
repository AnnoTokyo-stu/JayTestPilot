import ast
from pathlib import Path

import pytest
from pydantic import ValidationError

from browsers.locators import Candidate, LocatorSpec, Recommendation
from codegen.generate import render
from test_ir import LoginIR

EXAMPLE = Path(__file__).resolve().parents[1] / "codegen/login.json"


@pytest.fixture
def login_ir() -> LoginIR:
    return LoginIR.model_validate_json(EXAMPLE.read_text(encoding="utf-8"))


def verified_round() -> list[Recommendation]:
    results = []
    for target in ("email", "password", "login_button"):
        locator = LocatorSpec(strategy="testid", value=target)
        results.append(Recommendation(
            target=target,
            recommended=locator,
            review_required=False,
            candidates=[Candidate(
                locator=locator, match_count=1, visible=True, enabled=True,
                matched_element_ids=["el_fixture"], score=100
            )],
        ))
    return results


def test_ir_requires_business_assertion(login_ir: LoginIR) -> None:
    invalid = login_ir.model_dump()
    invalid["steps"].pop()
    with pytest.raises(ValidationError, match="account assertion"):
        LoginIR.model_validate(invalid)


def test_render_rejects_ambiguous_locator(login_ir: LoginIR) -> None:
    measured = verified_round()
    measured[0].candidates[0].match_count = 2
    with pytest.raises(ValueError, match="verified locator for email"):
        render(login_ir, [measured])


def test_render_quotes_input_and_keeps_business_assertion(login_ir: LoginIR) -> None:
    login_ir.purpose = '"quoted"\nsecond line'
    rounds = [verified_round(), verified_round()]
    source = render(login_ir, rounds)
    assert source == render(login_ir, rounds)
    assert login_ir.purpose in {node.value for node in ast.walk(ast.parse(source))
                                if isinstance(node, ast.Constant)}
    assert "ui.expect_logged_in(page, credentials.email)" in source
