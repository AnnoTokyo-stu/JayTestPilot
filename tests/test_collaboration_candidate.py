import json
from hashlib import sha256

import pytest
from benchmarks.collaboration_candidate import (
    MANIFEST,
    ORIGINAL,
    load_dataset,
    local_review,
    paired,
    summarize,
)

from app.collaboration import Answer


def test_candidate_frozen_gates(tmp_path):
    data, _ = load_dataset(MANIFEST, ORIGINAL)
    path = tmp_path / "tampered.json"
    for change in ({"rounds": 2}, {"thresholds": {}}, {"cases": data["cases"][:-1] + data["cases"][:1]}):
        path.write_text(json.dumps({**data, **change}))
        with pytest.raises(ValueError, match="manifest mismatch"):
            load_dataset(path, ORIGINAL)
        with pytest.raises(ValueError, match="cohort"):
            load_dataset(path, sha256(path.read_bytes()).hexdigest())


def test_candidate_trace_and_meter():
    data, cases = load_dataset(MANIFEST, ORIGINAL)
    pairs = [paired(case, n, i, True) for n in range(1, 4) for i, case in enumerate(cases)]
    score = summarize(data, pairs)
    assert score["score_gate"] == "HOLD" and score["decision"] == "PENDING_E03"
    assert not score["gates"]["live_provider"]
    assert pairs[0]["fallback_from"] == "analysis" and pairs[0]["review"] is None
    assert score["fallback_ms"] == 100 * score["fallbacks"]
    assert score["fallback_tokens"] == 100 * score["fallbacks"]
    assert sum(x["elapsed_ms"] for x in pairs[0]["ledger"][1:]) == 300
    assert sum(x["tokens"] for x in pairs[0]["ledger"][1:]) == 112
    pairs[0]["ledger"][0]["source"] = "LOCAL_RULE"
    with pytest.raises(ValueError, match="local review"):
        summarize(data, pairs)
    pairs[0]["ledger"][0]["source"] = "FIXTURE"
    pairs[0]["fallback_from"] = "review"
    with pytest.raises(ValueError, match="origin"):
        summarize(data, pairs)
    pairs[0]["fallback_from"] = "analysis"
    pairs[0]["fallback"]["tokens"] = None
    with pytest.raises(ValueError, match="Meter"):
        summarize(data, pairs)
    pairs[0]["ledger"][-1]["tokens"] = None
    incomplete = summarize(data, pairs)
    assert incomplete["fallback_tokens"] is None
    assert incomplete["tokens_ratio"] is None and not incomplete["gates"]["token_budget"]


def test_candidate_local_review_scope():
    gap = Answer(decision="INSUFFICIENT", evidence_ids=["log"])
    evidence = {"log": "No terminal result was captured"}
    assert local_review(evidence, gap) == gap
    assert local_review({**evidence, "new": "Final status recorded"}, gap) is None
    assert local_review({"log": "Status pending"}, gap) is None
    for decision in ("DEFECT", "CONFLICT"):
        assert local_review(evidence, Answer(decision=decision, evidence_ids=["log"])) is None


def test_candidate_blind_and_independent():
    _, cases = load_dataset(MANIFEST, ORIGINAL)
    case = cases[0]
    from benchmarks.collaboration_candidate import fixed_reply

    def provider(evidence, stage, prior, slot, *, instructions):
        assert evidence == case.evidence and evidence is not case.evidence
        if stage == "fallback":
            assert prior is None
        return fixed_reply(evidence, stage, prior, slot, instructions=instructions)

    row = paired(case, 1, 1, True, provider)
    assert row["fallback_from"] == "review"
    assert row["fallback_status"] == "INVALID"
    assert [entry["stage"] for entry in row["ledger"]] == ["baseline", "analysis", "review", "fallback"]
    assert row["ledger"][0]["prompt_sha256"] == row["ledger"][-1]["prompt_sha256"]
    assert row["baseline"] == paired(case, 1, 1, False)["baseline"]
