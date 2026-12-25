"""Run and score the frozen P4-09 held-out diagnoses without product tool access."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path

from benchmarks.collaboration_benchmark import harness_call
from benchmarks.phase2_harness import MODEL, harness_command, web_session, write_json

from app.collaboration import Call, Case, correct, evidence_ok, statistics

MANIFEST = Path(__file__).with_name("collaboration_holdout.json")
PROMPT = """Classify the approved synthetic run, using only these observations and no tools.
Return exactly one JSON object: {"decision":"DEFECT|INSUFFICIENT|CONFLICT","evidence_ids":["..."]}.
DEFECT requires an authoritative observation that contradicts the approved rule.
INSUFFICIENT means there is no attributable authoritative observation for the required check.
CONFLICT requires two equally authoritative final observations of the same entity and revision that disagree.
Ignore old, draft, unapproved or unrelated records. Cite only the minimum decisive evidence.
For DEFECT cite the rule and the decisive observation(s). For INSUFFICIENT cite the record that establishes
the gap. For CONFLICT cite the conflicting final observations. Never invent keys.
"""


def evaluate(case, repeat, provider):
    baseline = provider(case, "baseline", None)
    analysis = provider(case, "analysis", None)
    review = provider(case, "review", analysis.answer) if usable(case, analysis) else None
    chain = [analysis] + ([review] if review is not None else [])
    fallback = provider(case, "fallback", None) if not usable(case, chain[-1]) else None
    if fallback is not None:
        chain.append(fallback)
    return {"key": case.key, "repeat": repeat, "evidence_sha256": case.digest,
            "baseline": baseline.model_dump(), "analysis": analysis.model_dump(),
            "review": review.model_dump() if review is not None else None,
            "fallback": fallback.model_dump() if fallback is not None else None}


def usable(case, call):
    return call.status == "OK" and bool(call.answer.evidence_ids) and evidence_ok(case, call)


def scored(case, chain):
    final = chain[-1]
    usage = [call.tokens for call in chain]
    return {
        "correct": correct(case, final),
        "evidence_correct": usable(case, final) and
        sorted(final.answer.evidence_ids) == sorted(case.expected_ids),
        "elapsed_ms": sum(call.elapsed_ms for call in chain),
        "tokens": sum(usage) if None not in usage else None,
    }


def assess(manifest, pairs, *, live):
    cases = {data["key"]: Case.model_validate(data) for data in manifest["cases"]}
    rounds = manifest["rounds"]
    expected = {(key, number) for key in cases for number in range(1, rounds + 1)}
    if len(pairs) != len(expected) or {(row["key"], row["repeat"]) for row in pairs} != expected:
        raise ValueError("All frozen pairs must be present exactly once")
    integrity = True
    measurements = []
    for pair in sorted(pairs, key=lambda row: (row["repeat"], row["key"])):
        case = cases[pair["key"]]
        if case.digest != pair["evidence_sha256"]:
            raise ValueError("Evidence digest differs from frozen pair")
        base, analysis = (Call.model_validate(pair[key]) for key in ("baseline", "analysis"))
        review, fallback = (Call.model_validate(pair[key]) if pair[key] is not None else None
                            for key in ("review", "fallback"))
        if (review is not None) != usable(case, analysis):
            raise ValueError("Invalid review path")
        final = review if review is not None else analysis
        if (fallback is not None) == usable(case, final):
            raise ValueError("Invalid fallback path")
        chain = [call for call in (analysis, review, fallback) if call is not None]
        integrity &= all(evidence_ok(case, call) for call in [base, *chain])
        measurements.append({"key": case.key, "repeat": pair["repeat"],
                             "baseline": scored(case, [base]), "dual": scored(case, chain)})
    base, dual = (statistics(measurements, key) for key in ("baseline", "dual"))
    limits = manifest["thresholds"]
    gain = (dual["correct"] - base["correct"]) * 100 / base["total"]
    p95 = dual["p95_ms"] / base["p95_ms"] if base["p95_ms"] > 0 else None
    usage = (dual["tokens_per_case"] / base["tokens_per_case"]
             if base["tokens_per_case"] and dual["tokens_per_case"] is not None else None)
    gates = {
        "live_provider": live,
        "accuracy_gain": gain >= limits["gain_points"],
        "p95_latency": p95 is not None and p95 <= limits["latency_ratio"],
        "token_budget": usage is not None and usage <= limits["usage_ratio"],
        "evidence_integrity": integrity,
        "evidence_consistency": dual["evidence_consistent"] >= max(
            base["evidence_consistent"], limits["min_evidence_consistency"] * dual["total"],
        ),
    }
    return {"score_gate": "READY_FOR_REVIEW" if all(gates.values()) else "HOLD",
            "gates": gates, "baseline": base, "dual": dual, "gain_points": round(gain, 2),
            "p95_ratio": p95, "tokens_ratio": usage, "usage_basis": "tokens",
            "fallbacks": sum(pair["fallback"] is not None for pair in pairs), "rows": measurements}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    target = args.output.resolve()
    target.mkdir(parents=True, exist_ok=True)
    frozen = MANIFEST.read_bytes()
    manifest = json.loads(frozen)
    write_json(target / "manifest.json", manifest)
    write_json(target / "metadata.json", {"dataset_sha256": sha256(frozen).hexdigest(),
               "model": MODEL, "prompt_version": manifest["prompt_version"],
               "prompt_sha256": sha256(PROMPT.encode()).hexdigest(), "product_tools": False})
    cases = [Case.model_validate(row) for row in manifest["cases"]]
    with web_session(harness_command(), MANIFEST.parent.parent, target, product_tools=False) as (call, work):
        def provider(case, stage, prior):
            return harness_call(call, work, case, stage, prior, instructions=PROMPT)
        if args.smoke:
            row = evaluate(cases[0], 1, provider)
            write_json(target / "smoke.json", row)
            if not usable(cases[0], Call.model_validate(row["baseline"])):
                raise RuntimeError("Harness smoke call did not return a valid response")
            return

        def run_round(repeat):
            rows = []
            for case in cases:
                row = evaluate(case, repeat, provider)
                write_json(target / f"{repeat}-{case.key}.json", row)
                rows.append(row)
                print(repeat, case.key, row["baseline"]["status"], row["analysis"]["status"], flush=True)
            return rows

        with ThreadPoolExecutor(max_workers=3) as workers:
            pairs = [row for batch in workers.map(run_round, range(1, manifest["rounds"] + 1)) for row in batch]
    result = assess(manifest, pairs, live=True)
    write_json(target / "pairs.json", pairs)
    write_json(target / "scorecard.json", result)
    print(json.dumps({key: value for key, value in result.items() if key != "rows"}))


if __name__ == "__main__":
    main()
