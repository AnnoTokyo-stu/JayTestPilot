"""Import measured DeepSeek Harness usage for the diagnosis samples of an evaluation."""

import argparse
import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("harness", type=Path)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--project", required=True)
    parser.add_argument("--evaluation", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    client = build_opener(ProxyHandler({}))
    scope = urlencode({"project_id": args.project})

    def request(path, body=None):
        data = json.dumps(body).encode() if body else None
        with client.open(
            Request(
                f"{args.api}/api/v1/{path}?{scope}",
                data=data,
                headers={"Content-Type": "application/json"},
            ),
            timeout=15,
        ) as response:
            return json.load(response)

    evaluation = request(f"agent-evaluations/{args.evaluation}")
    samples = {
        row["run_id"]: row["key"]
        for row in evaluation["rows"]
        if row["key"].startswith("diagnosis.")
    }
    diagnoses = json.loads(args.harness.read_text(encoding="utf-8"))["diagnoses"]
    records = []
    for diagnosis in diagnoses:
        if not diagnosis.get("usage"):
            continue
        run_id = diagnosis["run_id"]
        sample = samples[run_id]
        source = (
            args.harness.parent
            / (sample.split(".")[1].zfill(2) + "-cart_failure")
            / "diagnosis.json"
        )
        digest = sha256(source.read_bytes()).hexdigest()
        observed_at = (
            diagnosis.get("observed_at")
            or datetime.fromtimestamp(source.stat().st_mtime, UTC).isoformat()
        )
        messages = json.loads(source.read_text(encoding="utf-8"))["messages"]
        usage = [message["usage"] for message in messages if message["usage"]]
        if diagnosis["usage"] != usage:
            raise ValueError(f"Usage does not match source evidence for {sample}")
        for index, entry in enumerate(usage, start=1):
            usage_fields = {
                "uncached_input": entry["inputTokens"],
                "cached_input": entry["cacheReadTokens"],
                "cache_write": entry["cacheWriteTokens"],
                "output": entry["outputTokens"],
            }
            if sum(usage_fields.values()) != entry["totalTokens"]:
                raise ValueError(
                    f"Usage totals do not match source evidence for {sample}, message {index}"
                )
            records.append(
                request(
                    "model-calls",
                    {
                        **usage_fields,
                        "provider": diagnosis["provider"],
                        "model": diagnosis["model"],
                        "reference": f"{diagnosis['session_id']}:{index}",
                        "observed_at": observed_at,
                        "evaluation_id": args.evaluation,
                        "sample_key": sample,
                        "evidence_sha256": digest,
                    },
                )
            )
    if not records:
        raise ValueError("No measured model usage found")
    args.output.write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"Imported {len(records)} measured calls from {len({row['sample_key'] for row in records})} samples"
    )


if __name__ == "__main__":
    main()
