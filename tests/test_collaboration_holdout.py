import json

import pytest
from benchmarks.collaboration_holdout import MANIFEST, assess, evaluate

from app.collaboration import Answer, Call, Case


def test_frozen_holdout_keeps_fixture_and_partial_runs_out_of_promotion():
    manifest = json.loads(MANIFEST.read_bytes())
    cases = [Case.model_validate(entry) for entry in manifest["cases"]]

    def substitute(case, stage, _prior):
        if stage == "analysis":
            return Call(status="TIMEOUT", elapsed_ms=20, tokens=0)
        return Call(status="OK", elapsed_ms=50, tokens=10,
                    answer=Answer(decision=case.expected, evidence_ids=list(case.expected_ids)))

    pairs = [evaluate(case, repeat, substitute) for repeat in range(1, 4) for case in cases]
    assert all(pair["review"] is None and pair["fallback"]["status"] == "OK" for pair in pairs)
    result = assess(manifest, pairs, live=False)
    assert result["score_gate"] == "HOLD"
    assert result["fallbacks"] == 36 and result["baseline"]["correct"] == result["dual"]["correct"] == 36
    assert result["dual"]["p95_ms"] == 70 and not result["gates"]["live_provider"]
    with pytest.raises(ValueError, match="exactly once"):
        assess(manifest, pairs[:-1] + [pairs[0]], live=True)
    pairs[0]["fallback"]["answer"]["evidence_ids"] = ["foreign"]
    assert not assess(manifest, pairs, live=True)["gates"]["evidence_integrity"]
