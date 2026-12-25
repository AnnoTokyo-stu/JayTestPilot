"""Render a validated login IR using measured, stable locator recommendations."""

import argparse
import ast
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from pydantic import TypeAdapter

from browsers.locators import LocatorSpec, Recommendation
from test_ir import LoginIR


def render(ir: LoginIR, rounds: list[list[Recommendation]]) -> str:
    selected: dict[str, str] = {}
    for step in ir.steps:
        if step.action not in {"fill_credential", "submit_login"}:
            continue
        locator_id = step.locator
        verified: list[LocatorSpec] = []
        for results in rounds:
            result = next((item for item in results if item.target == locator_id), None)
            if result and result.recommended and not result.review_required and any(
                candidate.locator == result.recommended and candidate.match_count == 1
                and candidate.visible and candidate.enabled and candidate.matched_element_ids
                for candidate in result.candidates
            ):
                verified.append(result.recommended)
        if not verified or len(verified) != len(rounds) or len(set(verified)) != 1:
            raise ValueError(f"Missing stable, verified locator for {locator_id}")
        selected[locator_id] = verified[0].model_dump_json(exclude_defaults=True)

    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent),
        undefined=StrictUndefined,
        keep_trailing_newline=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["python_literal"] = repr
    output = env.get_template("login.py.j2").render(ir=ir, locators=selected)
    ast.parse(output)
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ir", type=Path)
    parser.add_argument("locator_run_dir", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    ir = LoginIR.model_validate_json(args.ir.read_text(encoding="utf-8"))
    adapter = TypeAdapter(list[Recommendation])
    rounds = [
        adapter.validate_json(report.read_text(encoding="utf-8"))
        for report in sorted(args.locator_run_dir.glob("locator-round-*.json"))
    ]
    output = render(ir, rounds)
    args.output.write_text(output, encoding="utf-8")
    print(f"Validated IR and Python syntax: {args.output}")


if __name__ == "__main__":
    main()
