"""Offline P6-21 routing experiment. Never grants promotion or contacts a model."""

import argparse
import json
import re
from hashlib import sha256
from pathlib import Path

from benchmarks.collaboration_holdout import MANIFEST, PROMPT, assess, evaluate
from benchmarks.phase2_harness import MODEL, write_json

from app.collaboration import Answer, Call, Case

ORIGINAL = "8061535092a62e1a9d67d9c01b58459614cba35ca73f3ad01aeeff53c2c60c46"
GAP = re.compile(r"\b(?:missing|not recorded|no (?:trace|result|evidence|terminal)|unavailable)\b", re.I)
ROLES = {
    "baseline": PROMPT,
    "analysis": PROMPT + "Check entity, revision and finality before classifying.",
    "review": PROMPT + "Challenge attribution and conflicting final observations. Correct unsupported claims.",
    "fallback": PROMPT,
}


def load_dataset(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError("Frozen manifest mismatch")
    original = MANIFEST.read_bytes()
    if sha256(original).hexdigest() != ORIGINAL:
        raise ValueError("Reference manifest changed")
    reference, data = json.loads(original), json.loads(raw)
    cases = [Case.model_validate(item) for item in data["cases"]]
    if (data["thresholds"] != reference["thresholds"] or data["rounds"] != 3
            or len(cases) != 12 or len({c.key for c in cases}) != 12
            or len({c.digest for c in cases}) != 12
            or any(not c.expected_ids or not set(c.expected_ids) <= c.evidence.keys()
                   or len(set(c.expected_ids)) != len(c.expected_ids) for c in cases)):
        raise ValueError("Invalid frozen cohort or gates")
    return data, cases


def local_review(evidence, prior):
    # Narrow abstention only. Never confirm a finding or settle conflicting observations locally.
    if prior.decision != "INSUFFICIENT" or len(prior.evidence_ids) != 1:
        return None
    cited = prior.evidence_ids[0]
    if not GAP.search(evidence[cited]):
        return None
    if any(re.search(r"\b(final|authoritative|committed|confirmed)\b", text, re.I)
           for key, text in evidence.items() if key != cited):
        return None
    return Answer(decision="INSUFFICIENT", evidence_ids=[cited])


def fixed_reply(evidence, stage, prior, slot, *, instructions):
    """Deterministic workload, independent of labels. Durations and tokens are synthetic."""
    if not instructions:
        raise ValueError("Missing instructions")
    keys = sorted(evidence)
    if stage == "analysis" and slot == 0:
        return Call(status="TIMEOUT", elapsed_ms=200, tokens=12)
    if stage == "review" and slot == 1:
        return Call(status="INVALID", elapsed_ms=80, tokens=32)
    if stage == "review":
        return Call(status="OK", elapsed_ms=80, tokens=80, answer=prior)
    gap = next((key for key in keys if GAP.search(evidence[key])), None)
    answer = (Answer(decision="INSUFFICIENT", evidence_ids=[gap]) if gap else
              Answer(decision="DEFECT", evidence_ids=keys[:2]))
    return Call(status="OK", elapsed_ms=100, tokens=100, answer=answer)


def paired(case, repeat, slot, optimized, provider=fixed_reply):
    ledger = []

    def invoke(current, stage, prior):
        evidence = dict(current.evidence)
        checked = local_review(evidence, prior) if optimized and stage == "review" else None
        instructions = ROLES[stage] if optimized else PROMPT
        if checked:
            call = Call(status="OK", answer=checked, elapsed_ms=1, tokens=0)
        else:
            call = provider(evidence, stage, prior.model_copy(deep=True) if prior else None, slot, instructions=instructions)
        ledger.append({"stage": stage, "source": "LOCAL_RULE" if checked else "FIXTURE",
                       "status": call.status, "elapsed_ms": call.elapsed_ms, "tokens": call.tokens,
                       "prompt_sha256": None if checked else sha256(
                           instructions.encode()).hexdigest()})
        return call

    row = evaluate(case, repeat, invoke)
    row["ledger"] = ledger
    if row["fallback"]:
        failed = row["review"] or row["analysis"]
        row["fallback_from"] = "review" if row["review"] else "analysis"
        row["fallback_status"] = failed["status"]
    return row


def summarize(manifest, pairs):
    score = assess(manifest, pairs, live=False)
    cases = {case["key"]: case["evidence"] for case in manifest["cases"]}
    entries = [item for pair in pairs for item in pair["ledger"] if item["stage"] != "baseline"]
    for pair in pairs:
        stages = [stage for stage in ("baseline", "analysis", "review", "fallback") if pair[stage]]
        if [entry["stage"] for entry in pair["ledger"]] != stages:
            raise ValueError("Stage ledger mismatch")
        for item in pair["ledger"]:
            call = pair[item["stage"]]
            if item["source"] == "LOCAL_RULE":
                if (item["stage"] != "review" or item["prompt_sha256"] is not None
                        or call["tokens"] != 0 or call["status"] != "OK"):
                    raise ValueError("Invalid local review")
                prior = Answer.model_validate(pair["analysis"]["answer"])
                if local_review(cases[pair["key"]], prior) != Answer.model_validate(call["answer"]):
                    raise ValueError("Invalid local review")
            elif item["source"] != "FIXTURE":
                raise ValueError("Unknown provider")
            if any(item[key] != call[key] for key in ("status", "elapsed_ms", "tokens")):
                raise ValueError("Meter mismatch")
        if pair["fallback"] is not None:
            origin = "review" if pair["review"] else "analysis"
            if pair.get("fallback_from") != origin or pair.get("fallback_status") != pair[origin]["status"]:
                raise ValueError("Fallback origin mismatch")
    score.update(source="FIXTURE", metering="SYNTHETIC", decision="PENDING_E03",
                 fixture_calls=sum(item["source"] == "FIXTURE" for item in entries),
                 local_reviews=sum(item["source"] == "LOCAL_RULE" for item in entries),
                 fallback_ms=sum(item["elapsed_ms"] for item in entries if item["stage"] == "fallback"),
                 fallback_tokens=sum(item["tokens"] for item in entries if item["stage"] == "fallback")
                 if all(item["tokens"] is not None for item in entries if item["stage"] == "fallback") else None)
    return score


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--sha256", default=ORIGINAL)
    args = parser.parse_args()
    data, cases = load_dataset(args.manifest, args.sha256)
    args.output.mkdir(parents=True, exist_ok=False)
    write_json(args.output / "metadata.json", {
        "dataset_sha256": args.sha256, "model_reference_only": MODEL, "live": False,
        "candidate_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "thresholds": data["thresholds"], "rounds": 3, "default": "SINGLE",
    })
    for label in ("reference", "candidate"):
        pairs = [paired(case, repeat, slot, label == "candidate")
                 for repeat in range(1, 4) for slot, case in enumerate(cases)]
        score = summarize(data, pairs)
        write_json(args.output / f"{label}-pairs.json", pairs)
        write_json(args.output / f"{label}-score.json", score)
        print(label, score["score_gate"], score["fixture_calls"], score["local_reviews"], score["fallbacks"])


if __name__ == "__main__":
    main()
