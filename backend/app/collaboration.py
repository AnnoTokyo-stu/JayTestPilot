"""Fixed paired benchmark for a single or two-role synthetic diagnosis."""

from math import ceil
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.errors import ValidationFailed
from app.flow_compile import canonical, sha256

DATASET = "phase3-diagnosis-collaboration-v1"
PROMPT_VERSION = "diagnosis-paired-v1"
Decision = Literal["DEFECT", "INSUFFICIENT", "CONFLICT"]
Fault = Literal["none", "analysis", "review"]


class Case(BaseModel):
    key: str
    evidence: dict[str, str]
    expected: Decision
    expected_ids: tuple[str, ...]
    fault: Fault = "none"

    @property
    def digest(self) -> str:
        return sha256(canonical(self.evidence))


CASES = {case.key: case for case in [
    Case(key="cart-total", evidence={"assert": "Expected cart quantity 2, observed 1"},
         expected="DEFECT", expected_ids=("assert",)),
    Case(key="price-currency", evidence={"assert": "Expected EUR, response explicitly used USD"},
         expected="DEFECT", expected_ids=("assert",)),
    Case(key="login-status", evidence={"assert": "Fixture expected HTTP 200, returned HTTP 500"},
         expected="DEFECT", expected_ids=("assert",)),
    Case(key="blank-trace", evidence={"log": "Browser was closed before any assertion"},
         expected="INSUFFICIENT", expected_ids=("log",)),
    Case(key="network-only", evidence={"log": "Request timed out before a response was recorded"},
         expected="INSUFFICIENT", expected_ids=("log",)),
    Case(key="container-abort", evidence={"log": "Execution aborted before the target was reached"},
         expected="INSUFFICIENT", expected_ids=("log",)),
    Case(key="payment-conflict", evidence={"trace": "Same payment attempt returned PAID",
         "step": "Same payment attempt returned DECLINED; both sources have equal authority"},
         expected="CONFLICT", expected_ids=("step", "trace")),
    Case(key="count-conflict", evidence={"trace": "Same API result counted one item",
         "step": "Same API result counted two items; both sources have equal authority"},
         expected="CONFLICT", expected_ids=("step", "trace")),
    Case(key="invoice-conflict", evidence={"trace": "Same invoice total was 90",
         "step": "Same invoice total was 100; both sources have equal authority"},
         expected="CONFLICT", expected_ids=("step", "trace")),
    Case(key="analysis-timeout", evidence={"assert": "Expected success; business response was explicit failure"},
         expected="DEFECT", expected_ids=("assert",), fault="analysis"),
    Case(key="review-timeout", evidence={"log": "No application interaction was recorded"},
         expected="INSUFFICIENT", expected_ids=("log",), fault="review"),
    Case(key="review-retry", evidence={"assert": "Expected exact value 7, observed 5 in controlled data"},
         expected="DEFECT", expected_ids=("assert",), fault="review"),
]}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Answer(Strict):
    decision: Decision
    evidence_ids: list[Annotated[str, Field(min_length=1, max_length=16)]] = Field(max_length=4)


class Call(Strict):
    status: Literal["OK", "TIMEOUT", "INVALID"]
    answer: Answer | None = None
    elapsed_ms: int = Field(ge=0, le=120_000)
    tokens: int | None = Field(default=None, ge=0, le=100_000)
    tool_calls: int = Field(default=0, ge=0, le=100)

    @model_validator(mode="after")
    def consistent(self):
        if (self.status == "OK") != (self.answer is not None):
            raise ValueError("Only completed calls have an answer")
        return self


class Pair(Strict):
    key: str = Field(min_length=1, max_length=32)
    repeat: int = Field(ge=1, le=3)
    evidence_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    baseline: Call
    analysis: Call
    review: Call | None = None


class Round(Strict):
    dataset: Literal["phase3-diagnosis-collaboration-v1"]
    prompt_version: Literal["diagnosis-paired-v1"]
    source: Literal["fixture", "harness"]
    model: str = Field(pattern=r"^[A-Za-z0-9_./:-]{1,120}$")
    pairs: list[Pair] = Field(min_length=36, max_length=36)


def evidence_ok(case: Case, call: Call) -> bool:
    if call.tool_calls:
        return False
    if call.answer is None:
        return True
    return len(set(call.answer.evidence_ids)) == len(call.answer.evidence_ids) and all(
        identity in case.evidence for identity in call.answer.evidence_ids
    )


def correct(case: Case, call: Call) -> bool:
    return (call.status == "OK" and evidence_ok(case, call)
            and call.answer.decision == case.expected
            and sorted(call.answer.evidence_ids) == sorted(case.expected_ids))


def statistics(rows: list[dict], path: str) -> dict:
    values = [row[path] for row in rows]
    durations = sorted(value["elapsed_ms"] for value in values)
    tokens = [value["tokens"] for value in values]
    return {
        "correct": sum(value["correct"] for value in values), "total": len(values),
        "p95_ms": durations[ceil(len(durations) * 0.95) - 1],
        "tokens_per_case": round(sum(tokens) / len(tokens), 3)
        if all(value is not None for value in tokens) else None,
        "evidence_consistent": sum(value["evidence_correct"] for value in values),
    }


def compare(report: Round) -> dict:
    required = {(key, repeat) for key in CASES for repeat in range(1, 4)}
    found = {(pair.key, pair.repeat) for pair in report.pairs}
    if required != found or len(found) != len(report.pairs):
        raise ValidationFailed("Submit each fixed benchmark scenario exactly three times")
    rows = []
    integrity = True
    for pair in sorted(report.pairs, key=lambda item: (item.key, item.repeat)):
        case = CASES[pair.key]
        if case.digest != pair.evidence_sha256:
            raise ValidationFailed("Benchmark evidence digest does not match its fixed case")
        if (pair.analysis.status == "OK") != (pair.review is not None):
            raise ValidationFailed("Review runs only after analysis returns a structured output")
        collaboration = [pair.analysis] + ([pair.review] if pair.review else [])
        calls = [pair.baseline, *collaboration]
        integrity = integrity and all(evidence_ok(case, node) for node in calls)
        fallback = any(call.status != "OK" or not evidence_ok(case, call) for call in collaboration)
        if fallback:
            collaboration.append(pair.baseline)
        final = collaboration[-1]
        usage = [node.tokens for node in collaboration]
        rows.append({
            "key": case.key, "repeat": pair.repeat, "evidence_sha256": case.digest,
            "expected": case.expected, "baseline": {
                **pair.baseline.model_dump(), "correct": correct(case, pair.baseline),
                "evidence_correct": pair.baseline.answer is not None and evidence_ok(case, pair.baseline)
                and sorted(pair.baseline.answer.evidence_ids) == sorted(case.expected_ids),
            }, "analysis": pair.analysis.model_dump(),
            "review": pair.review.model_dump() if pair.review else None,
            "collaboration": {
                "answer": final.answer.model_dump() if final.answer else None,
                "correct": correct(case, final), "fallback": fallback,
                "disagreement": pair.review is not None and pair.analysis.answer != pair.review.answer,
                "evidence_correct": final.answer is not None and evidence_ok(case, final)
                and sorted(final.answer.evidence_ids) == sorted(case.expected_ids),
                "elapsed_ms": sum(node.elapsed_ms for node in collaboration),
                "tokens": sum(usage) if all(value is not None for value in usage) else None,
            },
        })
    single = statistics(rows, "baseline")
    dual = statistics(rows, "collaboration")
    gain = (dual["correct"] - single["correct"]) / len(rows)
    budget = (
        single["tokens_per_case"] is not None and single["tokens_per_case"] > 0
        and dual["tokens_per_case"] is not None
        and dual["tokens_per_case"] <= single["tokens_per_case"] * 1.5
        and dual["p95_ms"] <= single["p95_ms"] * 1.5
    )
    return {
        "rows": rows, "baseline": single, "collaboration": dual, "integrity": integrity,
        "gain_points": round(gain * 100, 2), "fallbacks": sum(row["collaboration"]["fallback"] for row in rows),
        "promotion": bool(report.source == "harness" and gain >= 0.1 and integrity and budget),
    }
