"""Generate a paired collaboration report from fixed synthetic evidence."""

import argparse
import json
import time
from pathlib import Path
from uuid import uuid4

from benchmarks.phase2_harness import (
    MODEL,
    assistant_output,
    harness_command,
    web_session,
    write_json,
)

from app.collaboration import (
    CASES,
    DATASET,
    PROMPT_VERSION,
    Answer,
    Call,
    Pair,
    Round,
    compare,
)

PROMPT = """Classify a synthetic test failure from the supplied observations only.
Use no tools. Reply with exactly one JSON object with keys decision and evidence_ids.
decision is DEFECT for an observed assertion mismatch, INSUFFICIENT for incomplete evidence,
or CONFLICT for equally authoritative observations that disagree. evidence_ids is a JSON
array of observation keys supporting the conclusion. Do not invent observations.
"""


def fixture(case, stage, _prior):
    proposed = case.expected
    if stage == "analysis" and case.expected == "CONFLICT":
        proposed = "INSUFFICIENT"
    return Call(status="OK", answer=Answer(decision=proposed, evidence_ids=list(case.expected_ids)),
                elapsed_ms=0)


def elapsed(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


def harness_call(call, workspace, case, stage, prior, *, instructions=PROMPT):
    started = time.monotonic()
    tools = 0
    try:
        prompt = instructions + "Observations: " + json.dumps(case.evidence, sort_keys=True)
        if stage == "review":
            prompt += "\nIndependently review this preliminary answer: " + prior.model_dump_json()
        session_id = call("session/create", cwd=str(workspace))["sessionId"]
        call("session/selectModel", sessionId=session_id, provider="deepseek-account", model=MODEL)
        call("session/prompt", sessionId=session_id, requestId=uuid4().hex, mode="queue",
             content=[{"type": "text", "text": prompt}])
        stopping = call("session/wait", sessionId=session_id, timeoutMs=20_000)
        result = assistant_output(stopping)
        contents = [block for message in result["messages"] for block in message["content"]]
        tools = sum(block["type"] == "tool-call" for block in contents)
        if stopping["reason"] != "idle":
            return Call(status="TIMEOUT", elapsed_ms=elapsed(started), tool_calls=tools)
        if not result["messages"] or any(message["model"] != MODEL for message in result["messages"]):
            return Call(status="INVALID", elapsed_ms=elapsed(started), tool_calls=tools)
        usage = [message["usage"] for message in result["messages"]]
        tokens = (sum(item["totalTokens"] for item in usage)
                  if usage and all(item and type(item.get("totalTokens")) is int for item in usage)
                  else None)
        answer = [block["text"] for block in contents if block["type"] == "text"][-1].strip()
        if answer.startswith("```json\n") and answer.endswith("\n```"):
            answer = answer[8:-4]
        return Call(status="OK", answer=Answer.model_validate_json(answer), elapsed_ms=elapsed(started),
                    tokens=tokens, tool_calls=tools)
    except TimeoutError:
        return Call(status="TIMEOUT", elapsed_ms=elapsed(started), tool_calls=tools)
    except (OSError, RuntimeError, ValueError, KeyError, IndexError):
        return Call(status="INVALID", elapsed_ms=elapsed(started), tool_calls=tools)


def paired(case, repeat, provider) -> Pair:
    def invoke(stage, prior=None):
        if stage == case.fault:
            return Call(status="TIMEOUT", elapsed_ms=250, tokens=0)
        return provider(case, stage, prior)

    baseline, analysis = invoke("baseline"), invoke("analysis")
    review = invoke("review", analysis.answer) if analysis.status == "OK" else None
    return Pair(key=case.key, repeat=repeat, evidence_sha256=case.digest, baseline=baseline,
                analysis=analysis, review=review)


def fixture_report() -> Round:
    return Round(dataset=DATASET, prompt_version=PROMPT_VERSION, source="fixture",
                 model="synthetic-fixture", pairs=[paired(case, repeat, fixture)
                 for repeat in range(1, 4) for case in CASES.values()])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--harness", action="store_true", help="Use the configured Harness model")
    options.add_argument("--smoke", action="store_true", help="Check one case with the Harness model")
    args = parser.parse_args()
    target = args.output.resolve()
    target.mkdir(parents=True, exist_ok=True)
    if args.harness or args.smoke:
        root = Path(__file__).resolve().parents[1]
        with web_session(harness_command(), root, target) as (call, workspace):
            def provider(case, stage, prior):
                return harness_call(call, workspace, case, stage, prior)

            if args.smoke:
                result = paired(CASES["cart-total"], 1, provider)
                write_json(target / "harness-smoke.json", result.model_dump())
                print(json.dumps({"single": result.baseline.status, "analysis": result.analysis.status,
                                  "review": result.review.status if result.review else None}))
                return
            pairs = []
            for repeat in range(1, 4):
                for case in CASES.values():
                    pair = paired(case, repeat, provider)
                    pairs.append(pair)
                    write_json(target / f"{repeat}-{case.key}.json", pair.model_dump())
                    print(repeat, case.key, pair.baseline.status, pair.analysis.status, flush=True)
            report = Round(dataset=DATASET, prompt_version=PROMPT_VERSION, source="harness",
                           model=MODEL, pairs=pairs)
    else:
        report = fixture_report()
    write_json(target / "collaboration.json", report.model_dump())
    result = compare(report)
    write_json(target / "collaboration-scored.json", result)
    print(json.dumps({key: value for key, value in result.items() if key != "rows"}))


if __name__ == "__main__":
    main()
