#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
cd "$repo"
mkdir -p artifacts/benchmarks
out=$(mktemp -d "$repo/artifacts/benchmarks/phase2-v1-XXXXXXXX")
printf 'Evidence directory: %s\n' "$out"
git rev-parse HEAD > "$out/git-head.txt"

compose=(docker compose --env-file .env -f infrastructure/compose/compose.yaml)
business_status=0
"${compose[@]}" run --rm --no-deps -T \
  --user "$(id -u):$(id -g)" \
  -v "$repo/benchmarks:/benchmark:ro" -v "$out:/output" \
  -e JTP_BENCHMARK_OUTPUT=/output -e PYTHONPATH=/app/backend:/app \
  --entrypoint python tests /benchmark/phase2_runs.py | tee "$out/business.log" || business_status=$?

harness_status=0
python3 "$repo/benchmarks/phase2_harness.py" "$out" "$@" || harness_status=$?
if (( business_status != 0 || harness_status != 0 )); then
  exit 1
fi
